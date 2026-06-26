import io
import json
import unittest
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS
from fractions import Fraction
import sys
import os

# Append project root to path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import app, parse_gps_coordinates

def create_test_image_with_exif(lat=48.8584, lng=2.2945, make="TestMake", model="TestModel", dt="2026:06:23 12:00:00"):
    """Helper to generate a JPEG in-memory with custom EXIF/GPS tags."""
    img = Image.new("RGB", (100, 100), color="blue")
    exif = img.getexif()
    
    # Standard tags
    exif[271] = make
    exif[272] = model
    exif[305] = "TestSoftware"
    exif[306] = dt
    
    # Exif Offset Sub-IFD
    exif_ifd = exif.get_ifd(0x8769)
    exif_ifd[36867] = dt  # DateTimeOriginal
    exif_ifd[36868] = dt  # DateTimeDigitized
    
    # GPS Sub-IFD
    gps_ifd = exif.get_ifd(0x8825)
    gps_ifd[1] = 'N' if lat >= 0 else 'S'
    
    lat_deg = int(abs(lat))
    lat_min_f = (abs(lat) - lat_deg) * 60
    lat_min = int(lat_min_f)
    lat_sec = (lat_min_f - lat_min) * 60
    gps_ifd[2] = (Fraction(lat_deg), Fraction(lat_min), Fraction(lat_sec).limit_denominator(1000000))
    
    gps_ifd[3] = 'E' if lng >= 0 else 'W'
    lng_deg = int(abs(lng))
    lng_min_f = (abs(lng) - lng_deg) * 60
    lng_min = int(lng_min_f)
    lng_sec = (lng_min_f - lng_min) * 60
    gps_ifd[4] = (Fraction(lng_deg), Fraction(lng_min), Fraction(lng_sec).limit_denominator(1000000))
    
    gps_ifd[5] = b'\x00'
    gps_ifd[6] = Fraction(150) # 150m
    
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif)
    out.seek(0)
    return out.read()

class EXIFSanitizerTestCase(unittest.TestCase):
    
    def setUp(self):
        self.app = app.test_client()
        self.app.testing = True

    def test_analyze_endpoint(self):
        # 1. Create a dummy image with EXIF metadata
        image_bytes = create_test_image_with_exif()
        
        # 2. Upload to /api/analyze
        response = self.app.post(
            '/api/analyze',
            data={'file': (io.BytesIO(image_bytes), 'test.jpg')},
            content_type='multipart/form-data'
        )
        
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        
        # 3. Check extraction results
        self.assertEqual(data["format"], "JPEG")
        self.assertEqual(data["metadata"]["camera_details"].get("Make"), "TestMake")
        self.assertEqual(data["metadata"]["camera_details"].get("Model"), "TestModel")
        self.assertEqual(data["metadata"]["timestamps"].get("Date Taken"), "2026:06:23 12:00:00")
        
        # Check GPS extraction
        self.assertIsNotNone(data["parsed_gps"])
        self.assertAlmostEqual(data["parsed_gps"]["lat"], 48.8584, places=3)
        self.assertAlmostEqual(data["parsed_gps"]["lng"], 2.2945, places=3)
        self.assertAlmostEqual(data["parsed_gps"]["alt"], 150.0, places=1)
        self.assertEqual(data["privacy_score"], "high")

    def test_quick_sanitize_endpoint(self):
        # 1. Create test image
        image_bytes = create_test_image_with_exif()
        
        # 2. Upload for Quick Clean (strip everything)
        response = self.app.post(
            '/api/sanitize',
            data={
                'file': (io.BytesIO(image_bytes), 'test.jpg'),
                'mode': 'quick'
            },
            content_type='multipart/form-data'
        )
        
        self.assertEqual(response.status_code, 200)
        sanitized_bytes = response.data
        
        # 3. Inspect sanitized image metadata
        img = Image.open(io.BytesIO(sanitized_bytes))
        exif = img.getexif()
        
        # Quick clean should completely remove EXIF headers
        self.assertFalse(exif)

    def test_selective_sanitize_endpoint(self):
        # 1. Create test image
        image_bytes = create_test_image_with_exif()
        
        # 2. Upload for Selective Clean: Strip GPS but keep Camera and Timestamps
        settings = {
            "strip_location": True,
            "strip_camera": False,
            "strip_timestamps": False
        }
        
        response = self.app.post(
            '/api/sanitize',
            data={
                'file': (io.BytesIO(image_bytes), 'test.jpg'),
                'mode': 'selective',
                'settings': json.dumps(settings)
            },
            content_type='multipart/form-data'
        )
        
        self.assertEqual(response.status_code, 200)
        sanitized_bytes = response.data
        
        # 3. Verify results
        img = Image.open(io.BytesIO(sanitized_bytes))
        exif = img.getexif()
        
        # Camera info (Make: 271, Model: 272) should remain
        self.assertEqual(exif.get(271), "TestMake")
        self.assertEqual(exif.get(272), "TestModel")
        
        # GPS Sub-IFD (34853 / 0x8825) must be wiped
        self.assertNotIn(34853, exif)

    def test_spoof_sanitize_endpoint(self):
        # 1. Create test image
        image_bytes = create_test_image_with_exif()
        
        # 2. Upload for Spoofing: Inject Paris decoy GPS and NASA camera make
        settings = {
            "make": "NASA",
            "model": "Hubble Space Camera",
            "software": "Decoy-OS v1",
            "datetime": "2030:01:01 00:00:00",
            "gps": {
                "lat": 34.0522,  # Los Angeles
                "lng": -118.2437,
                "alt": 85.0
            }
        }
        
        response = self.app.post(
            '/api/sanitize',
            data={
                'file': (io.BytesIO(image_bytes), 'test.jpg'),
                'mode': 'spoof',
                'settings': json.dumps(settings)
            },
            content_type='multipart/form-data'
        )
        
        self.assertEqual(response.status_code, 200)
        sanitized_bytes = response.data
        
        # 3. Verify spoofed EXIF is correctly saved in image
        img = Image.open(io.BytesIO(sanitized_bytes))
        exif = img.getexif()
        
        self.assertEqual(exif.get(271), "NASA")
        self.assertEqual(exif.get(272), "Hubble Space Camera")
        self.assertEqual(exif.get(305), "Decoy-OS v1")
        self.assertEqual(exif.get(306), "2030:01:01 00:00:00")
        
        # Verify GPS
        gps_ifd = exif.get_ifd(0x8825)
        self.assertIsNotNone(gps_ifd)
        
        lat, lon, alt = parse_gps_coordinates(gps_ifd)
        self.assertAlmostEqual(lat, 34.0522, places=3)
        self.assertAlmostEqual(lon, -118.2437, places=3)
        self.assertAlmostEqual(alt, 85.0, places=1)

if __name__ == '__main__':
    unittest.main()
