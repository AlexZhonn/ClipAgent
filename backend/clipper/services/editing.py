"""Validated edit settings and timestamp-preserving render operations."""
import json
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from clipper.services.media import _run, probe_video, MediaError


class EditOptions(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    aspect: Literal['landscape', 'portrait'] = 'landscape'
    framing: Literal['smart', 'fit', 'center'] = 'smart'
    subtitles: bool = True
    active_word: bool = True
    caption_style: Literal['vivid', 'classic'] = 'vivid'
    pov_text: str = Field(default='', max_length=240)
    font_size: int = Field(default=64, ge=28, le=90)
    text_color: str = Field(default='#FFFFFF', pattern=r'^#[0-9A-Fa-f]{6}$')
    highlight_color: str = Field(default='#FACC15', pattern=r'^#[0-9A-Fa-f]{6}$')
    subtitle_position: Literal['bottom', 'top'] = 'bottom'
    remove_silence: bool = False
    subtitle_language: str = Field(default='', max_length=40, pattern=r'^[\w -]*$')
    bilingual_subtitles: bool = False


class TrimRequest(EditOptions):
    start_time: float = Field(ge=0)
    end_time: float = Field(gt=0)

    @model_validator(mode='after')
    def valid_range(self):
        if not self.start_time < self.end_time:
            raise ValueError('end_time must be after start_time')
        if self.end_time - self.start_time > 600:
            raise ValueError('Exports are limited to ten minutes')
        return self


def grounded_pov(text: str, transcript: dict, start: float, end: float) -> bool:
    normalize = lambda value: ' '.join(value.split())
    source = normalize(' '.join(s['text'] for s in transcript['segments'] if s['start'] >= start and s['end'] <= end))
    return not text or normalize(text) in source


def crop_filter(source: Path, start: float, end: float, options: EditOptions) -> tuple[str, dict]:
    width, height = (1920, 1080) if options.aspect == 'landscape' else (1080, 1920)
    info = probe_video(source)
    mode = options.framing
    center = 0.5
    faces_seen = 0
    if mode == 'smart':
        import cv2
        from clipper.services.faces import FaceDetector
        detector = FaceDetector()
        capture = cv2.VideoCapture(str(source))
        boxes = []
        try:
            # Sample across the entire range. Preserve the group if a tight crop would cut anyone off.
            for index in range(12):
                capture.set(cv2.CAP_PROP_POS_MSEC, (start + (end-start) * index / 12) * 1000)
                ok, frame = capture.read()
                if not ok:
                    continue
                scale = min(1, 640 / frame.shape[1])
                small = cv2.resize(frame, None, fx=scale, fy=scale)
                detected = detector.detect(small)
                faces_seen = max(faces_seen, len(detected))
                boxes.extend((x / small.shape[1], (x+w) / small.shape[1]) for x,y,w,h in detected)
        finally:
            capture.release()
            detector.close()
        if boxes:
            left = min(box[0] for box in boxes)
            right = max(box[1] for box in boxes)
            center = (left + right) / 2
            crop_fraction = min(1, info['height'] * width / height / info['width'])
            mode = 'fit' if right-left + 0.12 > crop_fraction else 'center'
        else:
            # Without a reliable face, preserve the source instead of guessing what to cut off.
            mode = 'fit'
    if mode == 'fit':
        filters = f'scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2'
    else:
        filters = f'scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={width}:{height}:max(0\\,min(iw-ow\\,iw*{center:.5f}-ow/2)):(ih-oh)/2'
    return filters + ',setsar=1', {'framing': mode, 'faces_detected': faces_seen, 'width': width, 'height': height}


def clip_transcript(transcript: dict, ranges: list[tuple[float, float]]) -> dict:
    segments = []
    offset = 0.0
    for left, right in ranges:
        for segment in transcript['segments']:
            words = [dict(word, start=max(left, word['start']) - left + offset,
                          end=min(right, word['end']) - left + offset)
                     for word in segment.get('words', []) if word['end'] > left and word['start'] < right]
            if segment['end'] > left and segment['start'] < right:
                segments.append({'start': max(left, segment['start'])-left+offset,
                                 'end': min(right, segment['end'])-left+offset,
                                 'text': ' '.join(w['text'].strip() for w in words) if words else segment['text'], 'words': words})
        offset += right-left
    return {'language': transcript.get('language', 'und'), 'segments': segments}


def speech_ranges(transcript: dict, start: float, end: float) -> list[tuple[float, float]]:
    ranges = []
    for segment in transcript['segments']:
        for unit in segment.get('words') or [segment]:
            left, right = max(start, unit['start']-0.15), min(end, unit['end']+0.2)
            if right <= left:
                continue
            if ranges and left-ranges[-1][1] < 0.45:
                ranges[-1] = (ranges[-1][0], max(right, ranges[-1][1]))
            else:
                ranges.append((left, right))
    if not ranges:
        raise MediaError('No speech timestamps available for silence removal')
    if len(ranges) > 200:
        raise MediaError('Too many speech cuts; shorten the clip or disable silence removal')
    return ranges


def _font(size: int, bold: bool = False, text: str = ''):
    from PIL import ImageFont
    bold_fonts = ['/System/Library/Fonts/Supplemental/Arial Bold.ttf',
                  '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', 'C:/Windows/Fonts/arialbd.ttf']
    # Prefer a Unicode face for CJK and other scripts outside Latin/Greek/Cyrillic.
    candidates = [os.getenv('CLIPPER_FONT_PATH', ''),
                  *(bold_fonts if bold and all(ord(c) < 0x2000 for c in text) else []),
                  '/System/Library/Fonts/Supplemental/Arial Unicode.ttf',
                  '/System/Library/Fonts/Supplemental/Arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
                  'C:/Windows/Fonts/arial.ttf']
    for path in candidates:
        if path and Path(path).is_file():
            return ImageFont.truetype(path, size)
    raise MediaError('Set CLIPPER_FONT_PATH to a Unicode TrueType font to render subtitles')


def _draw_classic(image, text: str, top: int, options: EditOptions, active: int = -1):
    from PIL import ImageDraw
    draw = ImageDraw.Draw(image)
    width = image.width - 120
    tokens = text.split()
    size = options.font_size
    while True:
        font = _font(size)
        lines, line = [], []
        too_wide = False
        for index, token in enumerate(tokens):
            too_wide = too_wide or draw.textlength(token, font=font) > width
            if line and draw.textlength(' '.join(word for _, word in line) + ' ' + token, font=font) > width:
                lines.append(line)
                line = []
            line.append((index, token))
        if line:
            lines.append(line)
        if len(lines) <= 4 and not too_wide:
            break
        size -= 2
        if size < 20:
            raise MediaError('Caption text is too long to fit safely in this frame')
    top = min(top, image.height - len(lines)*(size+14) - 60)
    for row, line in enumerate(lines):
        line_width = draw.textlength(' '.join(word for _, word in line), font=font)
        x, y = (image.width-line_width)/2, top + row * (size+14)
        draw.rounded_rectangle((x-18, y-8, x+line_width+18, y+size+14), radius=12, fill=(0,0,0,180))
        for index, token in line:
            draw.text((x,y), token, font=font, fill=options.highlight_color if index == active else options.text_color,
                      stroke_width=2, stroke_fill='black')
            x += draw.textlength(token + ' ', font=font)


def _draw_text(image, text: str, top: int, options: EditOptions, active: int = -1, *, role: str = 'caption', max_height: int | None = None):
    if options.caption_style == 'classic' and max_height is None:
        return _draw_classic(image, text, top, options, active)
    from PIL import ImageDraw, ImageColor
    draw = ImageDraw.Draw(image)
    is_pov = role == 'pov'
    width = image.width - 180
    size = round(options.font_size * (1.18 if is_pov else 1))
    tokens = text.split()
    if not tokens:
        return
    while True:
        font = _font(size, bold=True, text=text)
        gap = draw.textlength(' ', font=font) + (0 if is_pov else 12)
        measure = lambda row: sum(draw.textlength(word, font=font) for _, word in row) + gap * max(0, len(row)-1)
        lines, line = [], []
        for index, token in enumerate(tokens):
            # Long words and unspaced CJK text wrap without dropping characters.
            chunks, chunk = [], ''
            for char in token:
                if chunk and draw.textlength(chunk + char, font=font) > width:
                    chunks.append(chunk)
                    chunk = ''
                chunk += char
            chunks.append(chunk)
            for piece in chunks:
                if line and measure(line + [(index, piece)]) > width:
                    lines.append(line)
                    line = []
                line.append((index, piece))
        if line:
            lines.append(line)
        line_height = round(size * 1.35)
        block_height = len(lines) * line_height + (68 if is_pov else 16)
        if len(lines) <= (4 if is_pov else 3) and block_height <= (max_height or image.height * .30):
            break
        size -= 2
        if size < 20:
            raise MediaError('Caption text is too long to fit safely in this frame')
    top = max(36, min(top, image.height - block_height - 72))
    accent = ImageColor.getrgb(options.highlight_color)
    contrast = '#111827' if sum(c * w for c, w in zip(accent, (.2126, .7152, .0722))) > 150 else '#FFFFFF'
    if is_pov:
        longest = max(measure(line) for line in lines)
        left = (image.width - longest) / 2 - 32
        right = image.width - left
        draw.rounded_rectangle((left+5, top+7, right+5, top+block_height+7), radius=22, fill=(0, 0, 0, 90))
        draw.rounded_rectangle((left, top, right, top+block_height), radius=22, fill=(12, 17, 29, 224))
        draw.rounded_rectangle((left, top+22, left+6, top+block_height-22), radius=3, fill=accent)
        badge_font = _font(22, bold=True)
        draw.rounded_rectangle((left+25, top+16, left+103, top+48), radius=9, fill=accent)
        draw.text((left+39, top+20), 'POV', font=badge_font, fill=contrast, anchor='lt')
        text_top = top + 62
    else:
        text_top = top + 8
    for row, line in enumerate(lines):
        line_width = measure(line)
        x, y = (image.width-line_width)/2, text_top + row*line_height
        for index, token in line:
            token_width = draw.textlength(token, font=font)
            highlighted = not is_pov and index == active
            if highlighted:
                draw.rounded_rectangle((x-10, y-8, x+token_width+10, y+size+10), radius=12, fill=accent)
                draw.text((x, y), token, font=font, fill=contrast, anchor='lt')
            else:
                draw.text((x+2, y+4), token, font=font, fill=(0, 0, 0, 180), stroke_width=4, stroke_fill=(0, 0, 0, 180), anchor='lt')
                draw.text((x, y), token, font=font, fill=options.text_color,
                          stroke_width=1 if is_pov else 3, stroke_fill=(12, 17, 29, 240), anchor='lt')
            x += token_width + gap


def caption_cues(transcript: dict, options: EditOptions) -> list[tuple[float, float, str, int]]:
    cues = []
    if not options.subtitles:
        return cues
    group_size = 4 if options.caption_style == 'vivid' else 6
    for segment in transcript['segments']:
        words = segment.get('words', [])
        if not words:
            cues.append((segment['start'], segment['end'], segment['text'], -1))
            continue
        for begin in range(0, len(words), group_size):
            group = words[begin:begin+group_size]
            text = ' '.join(w['text'].strip() for w in group)
            if options.active_word:
                for index, word in enumerate(group):
                    # A word timestamp can contain several whitespace-separated tokens.
                    first_token = len(' '.join(w['text'].strip() for w in group[:index]).split())
                    cues.append((word['start'], word['end'], text, first_token))
            # Keep the phrase visible between words without claiming a word is spoken.
            cues.append((group[0]['start'], group[-1]['end'], text, -1))
    return cues


def overlay_sequence(folder: Path, transcript: dict, duration: float, options: EditOptions, width: int, height: int) -> Path:
    from PIL import Image
    cues = caption_cues(transcript, options)
    translations = [(s['start'], s['end'], s['translation_text']) for s in transcript['segments']
                    if options.subtitles and s.get('translation_text')]
    boundaries = sorted({0.0, duration, *(max(0, min(duration, t)) for cue in cues for t in cue[:2]),
                         *(max(0, min(duration, t)) for cue in translations for t in cue[:2])})
    lines = []
    for index, (left, right) in enumerate(zip(boundaries, boundaries[1:])):
        if right <= left:
            continue
        frame = Image.new('RGBA', (width, height), (0,0,0,0))
        if options.pov_text:
            _draw_text(frame, options.pov_text, 100 if options.subtitle_position == 'bottom' else height-380, options, role='pov')
        cue = next((cue for cue in cues if cue[0] <= (left+right)/2 < cue[1]), None)
        if cue:
            caption_top = height-480 if translations else height-380
            _draw_text(frame, cue[2], caption_top if options.subtitle_position == 'bottom' else 100,
                       options, cue[3], max_height=180 if translations else None)
        translation = next((cue for cue in translations if cue[0] <= (left+right)/2 < cue[1]), None)
        if translation:
            secondary = options.model_copy(update={'font_size': max(28, round(options.font_size * .72))})
            _draw_text(frame, translation[2], height-280 if options.subtitle_position == 'bottom' else 300,
                       secondary, max_height=180)
        name = f'overlay-{index}.png'
        frame.save(folder / name)
        lines.extend([f"file '{name}'", 'option framerate 100', f'duration {right-left:.6f}'])
    lines.append(f"file '{name}'")
    lines.append('option framerate 100')
    path = folder / 'overlays.txt'
    path.write_text('\n'.join(lines) + '\n')
    return path


def srt_text(transcript: dict) -> str:
    def time(value):
        milliseconds = max(0, round(value*1000))
        hours, milliseconds = divmod(milliseconds, 3600000)
        minutes, milliseconds = divmod(milliseconds, 60000)
        seconds, milliseconds = divmod(milliseconds, 1000)
        return f'{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}'
    return '\n\n'.join(f"{i+1}\n{time(s['start'])} --> {time(s['end'])}\n{s['text']}"
                       + (f"\n{s['translation_text']}" if s.get('translation_text') else '')
                       for i,s in enumerate(transcript['segments'])) + '\n'


def merge_bilingual(original: dict, translated: dict) -> dict:
    if len(original['segments']) != len(translated['segments']):
        raise MediaError('Translated captions do not match the original segments')
    segments = []
    for source, target in zip(original['segments'], translated['segments']):
        if ((source['start'], source['end']) != (target['start'], target['end'])
                or not isinstance(target.get('text'), str) or not target['text'].strip()):
            raise MediaError('Translated captions do not match the original timing or text format')
        segments.append({**source, 'translation_text': target['text']})
    return {**original, 'segments': segments, 'translation_language': translated.get('language')}


def render_clip(source: Path, destination: Path, transcript: dict, request: TrimRequest, translator=None) -> dict:
    ranges = speech_ranges(transcript, request.start_time, request.end_time) if request.remove_silence else [(request.start_time, request.end_time)]
    captions = clip_transcript(transcript, ranges)
    if (request.subtitle_language or request.bilingual_subtitles) and request.subtitles:
        if translator is None:
            raise MediaError("Subtitle translation requires a configured provider")
        translated = translator(captions, request.subtitle_language or 'Simplified Chinese')
        captions = merge_bilingual(captions, translated) if request.bilingual_subtitles else translated
    duration = sum(right-left for left,right in ranges)
    framing, info = crop_filter(source, request.start_time, request.end_time, request)
    with tempfile.TemporaryDirectory(prefix='render-', dir=destination.parent) as work:
        folder = Path(work)
        # Input seeking keeps short exports from decoding the entire recording.
        args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-ss', str(request.start_time), '-i', str(source)]
        if len(ranges) == 1:
            graph = f'[0:v]trim=start={ranges[0][0]-request.start_time}:duration={duration},setpts=PTS-STARTPTS,{framing}[base];[0:a]atrim=start={ranges[0][0]-request.start_time}:duration={duration},asetpts=PTS-STARTPTS[a]'
        else:
            parts = []
            for index,(left,right) in enumerate(ranges):
                parts += [f'[0:v]trim=start={left-request.start_time}:end={right-request.start_time},setpts=PTS-STARTPTS[v{index}]',
                          f'[0:a]atrim=start={left-request.start_time}:end={right-request.start_time},asetpts=PTS-STARTPTS[a{index}]']
            inputs = ''.join(f'[v{i}][a{i}]' for i in range(len(ranges)))
            graph = ';'.join(parts) + f';{inputs}concat=n={len(ranges)}:v=1:a=1[cut][a];[cut]{framing}[base]'
        if request.subtitles or request.pov_text:
            overlay = overlay_sequence(folder, captions, duration, request, info['width'], info['height'])
            args += ['-f', 'concat', '-safe', '0', '-i', str(overlay)]
            graph += ';[base][1:v]overlay=eof_action=repeat:format=auto,format=yuv420p[v]'
        else:
            graph += ';[base]format=yuv420p[v]'
        args += ['-filter_complex', graph, '-map', '[v]', '-map', '[a]', '-t', str(duration), '-r', '30',
                 '-c:v', 'libx264', '-preset', 'veryfast', '-threads', '2', '-c:a', 'aac', '-movflags', '+faststart', str(destination)]
        _run(args)
    actual = probe_video(destination)
    if abs(actual['duration'] - duration) > 0.3 or (actual['width'], actual['height']) != (info['width'], info['height']):
        raise MediaError('Rendered clip failed duration or resolution validation')
    destination.with_suffix('.srt').write_text(srt_text(captions), encoding='utf-8')
    return {**info, 'duration': actual['duration'], 'speech_ranges': ranges}
