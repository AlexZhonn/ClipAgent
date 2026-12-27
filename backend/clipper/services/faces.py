"""Optional MediaPipe detector with an OpenCV fallback that needs no model download."""
import os
from pathlib import Path


class FaceDetector:
    def __init__(self):
        import cv2
        self.cv2 = cv2
        self.task = None
        model = os.getenv('CLIPPER_FACE_MODEL_PATH', '')
        if model:
            if not Path(model).is_file():
                raise ValueError('CLIPPER_FACE_MODEL_PATH does not exist')
            import mediapipe as mp
            self.mp = mp
            self.task = mp.tasks.vision.FaceDetector.create_from_options(mp.tasks.vision.FaceDetectorOptions(
                base_options=mp.tasks.BaseOptions(model_asset_path=model), min_detection_confidence=.6))
        else:
            self.cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')

    def detect(self, frame):
        if self.task:
            image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB,
                                  data=self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2RGB))
            return [(item.bounding_box.origin_x, item.bounding_box.origin_y,
                     item.bounding_box.width, item.bounding_box.height) for item in self.task.detect(image).detections]
        return self.cascade.detectMultiScale(self.cv2.cvtColor(frame, self.cv2.COLOR_BGR2GRAY), 1.1, 5)

    def close(self):
        if self.task:
            self.task.close()
