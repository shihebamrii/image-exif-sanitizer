import os
import io
import json
import logging
from fractions import Fraction
from flask import Flask, request, jsonify, send_file, render_template
from flask_cors import CORS
from PIL import Image
from PIL.ExifTags import TAGS, GPSTAGS

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

PORT = int(os.environ.get("PORTAL_PORT", "5004"))

def float_to_rational(f):
    """Helper to convert float to Fraction for EXIF."""
    if f is None:
        return Fraction(0, 1)
    try:
        return Fraction(f).limit_denominator(1000000)
    except Exception:
        return Fraction(0, 1)

def convert_rational(val):
    """Converts EXIF rational tuple or Pillow IFDRational to float."""
    if val is None:
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        if isinstance(val, tuple) and len(val) == 2:
            return float(val[0]) / float(val[1])
        return 0.0

def parse_gps_coordinates(gps_ifd):
    """Parses raw GPS IFD values to decimal degrees and alt."""
    # GPSTAGS mapping references:
    # 1: GPSLatitudeRef, 2: GPSLatitude, 3: GPSLongitudeRef, 4: GPSLongitude, 5: GPSAltitudeRef, 6: GPSAltitude
    lat_val = gps_ifd.get(2) or gps_ifd.get('GPSLatitude')
    lat_ref = gps_ifd.get(1) or gps_ifd.get('GPSLatitudeRef')
    lon_val = gps_ifd.get(4) or gps_ifd.get('GPSLongitude')
    lon_ref = gps_ifd.get(3) or gps_ifd.get('GPSLongitudeRef')
    alt_val = gps_ifd.get(6) or gps_ifd.get('GPSAltitude')
    alt_ref = gps_ifd.get(5) or gps_ifd.get('GPSAltitudeRef')
    
    lat = None
    lon = None
    alt = None
    
    if lat_val and len(lat_val) == 3:
        d = convert_rational(lat_val[0])
        m = convert_rational(lat_val[1])
        s = convert_rational(lat_val[2])
        lat = d + (m / 60.0) + (s / 3600.0)
        # Handle string or bytes
        ref = lat_ref.decode('utf-8', errors='ignore') if isinstance(lat_ref, bytes) else str(lat_ref)
        if ref.upper() == 'S':
            lat = -lat
            
    if lon_val and len(lon_val) == 3:
        d = convert_rational(lon_val[0])
        m = convert_rational(lon_val[1])
        s = convert_rational(lon_val[2])
        lon = d + (m / 60.0) + (s / 3600.0)
        ref = lon_ref.decode('utf-8', errors='ignore') if isinstance(lon_ref, bytes) else str(lon_ref)
        if ref.upper() == 'W':
            lon = -lon
            
    if alt_val:
        alt = convert_rational(alt_val)
        ref = alt_ref.decode('utf-8', errors='ignore') if isinstance(alt_ref, bytes) else str(alt_ref)
        try:
            # 0 = above sea level, 1 = below sea level
            if ref and int(ref) == 1:
                alt = -alt
        except ValueError:
            # some alt_ref could be raw bytes or different format
            if isinstance(alt_ref, bytes) and alt_ref == b'\x01':
                alt = -alt
            
    return lat, lon, alt

def format_gps_to_readable(gps_ifd):
    """Generates human-readable string descriptions for GPS info."""
    lat_val = gps_ifd.get(2)
    lat_ref = gps_ifd.get(1)
    lon_val = gps_ifd.get(4)
    lon_ref = gps_ifd.get(3)
    alt_val = gps_ifd.get(6)
    alt_ref = gps_ifd.get(5)
    
    readable = {}
    if lat_val and len(lat_val) == 3 and lat_ref:
        d = convert_rational(lat_val[0])
        m = convert_rational(lat_val[1])
        s = convert_rational(lat_val[2])
        ref = lat_ref.decode('utf-8') if isinstance(lat_ref, bytes) else str(lat_ref)
        readable["Latitude"] = f"{int(d)}° {int(m)}' {s:.2f}\" {ref}"
        
    if lon_val and len(lon_val) == 3 and lon_ref:
        d = convert_rational(lon_val[0])
        m = convert_rational(lon_val[1])
        s = convert_rational(lon_val[2])
        ref = lon_ref.decode('utf-8') if isinstance(lon_ref, bytes) else str(lon_ref)
        readable["Longitude"] = f"{int(d)}° {int(m)}' {s:.2f}\" {ref}"
        
    if alt_val:
        alt = convert_rational(alt_val)
        ref = alt_ref.decode('utf-8') if isinstance(alt_ref, bytes) else str(alt_ref)
        try:
            suffix = "below sea level" if ref and int(ref) == 1 else "above sea level"
        except ValueError:
            suffix = "below sea level" if isinstance(alt_ref, bytes) and alt_ref == b'\x01' else "above sea level"
        readable["Altitude"] = f"{alt:.1f}m {suffix}"
        
    return readable

def extract_all_metadata(img, filename, file_size):
    """Extracts all metadata and generates a detailed report."""
    report = {
        "filename": filename,
        "format": img.format,
        "width": img.width,
        "height": img.height,
        "size_bytes": file_size,
        "privacy_score": "safe",
        "threat_metrics": {
            "has_gps": False,
            "has_camera_info": False,
            "has_timestamps": False,
            "score_val": 0
        },
        "metadata": {
            "image_properties": {
                "Dimensions": f"{img.width}x{img.height}",
                "Format": img.format,
                "Color Mode": img.mode
            },
            "camera_details": {},
            "timestamps": {},
            "gps_data": {},
            "raw_exif": {}
        },
        "parsed_gps": None
    }
    
    # Process EXIF if available
    exif = img.getexif()
    if exif:
        # 1. Raw EXIF dumping (simplified tags)
        for tag_id, value in exif.items():
            tag_name = TAGS.get(tag_id, str(tag_id))
            if isinstance(value, bytes):
                try:
                    value = value.decode('utf-8', errors='replace')
                except Exception:
                    value = value.hex()
            report["metadata"]["raw_exif"][tag_name] = str(value)
            
            # Match camera and metadata in 0th IFD
            if tag_name == "Make":
                report["metadata"]["camera_details"]["Make"] = str(value)
            elif tag_name == "Model":
                report["metadata"]["camera_details"]["Model"] = str(value)
            elif tag_name == "Software":
                report["metadata"]["camera_details"]["Software"] = str(value)
            elif tag_name == "DateTime":
                report["metadata"]["timestamps"]["Date Modified"] = str(value)

        # 2. Extract nested EXIF IFD info (Shutter speed, original dates, etc.)
        # Exif IFD offset is 34665 (0x8769)
        exif_ifd = exif.get_ifd(0x8769)
        if exif_ifd:
            for tag_id, value in exif_ifd.items():
                tag_name = TAGS.get(tag_id, str(tag_id))
                if isinstance(value, bytes):
                    try:
                        value = value.decode('utf-8', errors='replace')
                    except Exception:
                        value = value.hex()
                
                # Check for camera tags in sub-IFD
                if tag_name in ("LensMake", "LensModel", "BodySerialNumber", "LensSerialNumber"):
                    report["metadata"]["camera_details"][tag_name] = str(value)
                elif tag_name == "DateTimeOriginal":
                    report["metadata"]["timestamps"]["Date Taken"] = str(value)
                elif tag_name == "DateTimeDigitized":
                    report["metadata"]["timestamps"]["Date Digitized"] = str(value)
                
                # Expose specific EXIF tags in raw/details
                if tag_name not in report["metadata"]["raw_exif"]:
                    report["metadata"]["raw_exif"][tag_name] = str(value)

        # 3. Extract GPS coordinates
        # GPS IFD offset is 34853 (0x8825)
        gps_ifd = exif.get_ifd(0x8825)
        if gps_ifd:
            lat, lon, alt = parse_gps_coordinates(gps_ifd)
            if lat is not None and lon is not None:
                report["parsed_gps"] = {
                    "lat": lat,
                    "lng": lon,
                    "alt": alt
                }
                report["threat_metrics"]["has_gps"] = True
                report["metadata"]["gps_data"] = format_gps_to_readable(gps_ifd)
            
            # Map standard GPSTags
            for tag_id, value in gps_ifd.items():
                tag_name = GPSTAGS.get(tag_id, str(tag_id))
                if isinstance(value, bytes):
                    try:
                        value = value.decode('utf-8', errors='replace')
                    except Exception:
                        value = value.hex()
                report["metadata"]["raw_exif"][f"GPS_{tag_name}"] = str(value)

    # Assess threat metrics
    threats = report["threat_metrics"]
    if report["metadata"]["camera_details"]:
        threats["has_camera_info"] = True
    if report["metadata"]["timestamps"]:
        threats["has_timestamps"] = True
        
    # Calculate score
    score = 0
    if threats["has_gps"]:
        score += 60  # GPS location is critical
    if threats["has_camera_info"]:
        score += 20  # Device information is medium risk
    if threats["has_timestamps"]:
        score += 20  # Date/times expose activity timelines
        
    threats["score_val"] = score
    if score >= 60:
        report["privacy_score"] = "high"
    elif score >= 20:
        report["privacy_score"] = "medium"
    else:
        report["privacy_score"] = "safe"
        
    return report

@app.route('/')
def home():
    """Fallback web endpoint serving the analyzer front-page."""
    try:
        return render_template("index.html")
    except Exception:
        return "EXIF Forensic Sanitizer Backend Running."

@app.route('/api/analyze', methods=['POST'])
def analyze_image():
    """Extracts and returns metadata analysis report for uploaded image."""
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
        
    file = request.files['file']
    if not file.filename:
        return jsonify({"error": "Empty filename"}), 400

    try:
        # Read the file fully in-memory
        image_bytes = file.read()
        file_size = len(image_bytes)
        
        img = Image.open(io.BytesIO(image_bytes))
        report = extract_all_metadata(img, file.filename, file_size)
        return jsonify(report)
    except Exception as e:
        logger.error(f"Failed to analyze image: {e}", exc_info=True)
        return jsonify({"error": f"Invalid or corrupt image: {str(e)}"}), 400

@app.route('/api/sanitize', methods=['POST'])
def sanitize_image():
    """Sanitizes or spoofs image metadata in-memory, returning the clean file."""
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
        
    file = request.files['file']
    mode = request.form.get("mode", "quick")  # "quick", "selective", "spoof"
    
    settings = {}
    settings_raw = request.form.get("settings", "{}")
    try:
        settings = json.loads(settings_raw)
    except Exception:
        pass

    try:
        # Read in-memory
        image_bytes = file.read()
        original_format = Image.open(io.BytesIO(image_bytes)).format
        
        img = Image.open(io.BytesIO(image_bytes))
        
        out_exif = None
        keep_icc = True

        if mode == "quick":
            # Strip everything: leave out_exif as None
            keep_icc = False
        elif mode == "selective":
            # Selective clean based on toggles
            exif = img.getexif()
            if exif:
                # Categories to wipe
                wipe_location = settings.get("strip_location", True)
                wipe_camera = settings.get("strip_camera", True)
                wipe_timestamps = settings.get("strip_timestamps", True)
                wipe_thumbnail = settings.get("strip_thumbnail", True)
                keep_icc = not settings.get("strip_icc", False)

                # Clone EXIF dictionary to drop specific tags
                out_exif = Image.Exif()
                for tag_id, value in exif.items():
                    # Skip offset tags: Pillow will recreate them automatically
                    if tag_id in (34665, 34853, 40965):
                        continue

                    tag_name = TAGS.get(tag_id, str(tag_id))
                    
                    # 2. Skip Camera Make, Model, Software
                    if tag_name in ("Make", "Model", "Software"):
                        if not wipe_camera:
                            out_exif[tag_id] = value
                        continue
                        
                    # 3. Skip DateTime
                    if tag_name == "DateTime":
                        if not wipe_timestamps:
                            out_exif[tag_id] = value
                        continue
                        
                    # Transfer other tags
                    out_exif[tag_id] = value

                # Sub-IFDs
                # 0x8769 is Exif Offset
                exif_ifd = exif.get_ifd(0x8769)
                if exif_ifd:
                    out_exif_ifd = out_exif.get_ifd(0x8769)
                    for tag_id, value in exif_ifd.items():
                        tag_name = TAGS.get(tag_id, str(tag_id))
                        
                        # Date tags in sub-IFD
                        if tag_name in ("DateTimeOriginal", "DateTimeDigitized"):
                            if not wipe_timestamps:
                                out_exif_ifd[tag_id] = value
                            continue
                            
                        # Camera/Lens tags in sub-IFD
                        if tag_name in ("LensMake", "LensModel", "BodySerialNumber", "LensSerialNumber"):
                            if not wipe_camera:
                                out_exif_ifd[tag_id] = value
                            continue
                            
                        out_exif_ifd[tag_id] = value

                # GPS sub-IFD (fallback if location kept but sub-IFD wasn't fully deep copied)
                if not wipe_location:
                    gps_ifd = exif.get_ifd(0x8825)
                    if gps_ifd:
                        out_gps_ifd = out_exif.get_ifd(0x8825)
                        for tag_id, value in gps_ifd.items():
                            out_gps_ifd[tag_id] = value
        
        elif mode == "spoof":
            # Inject fake/spoofed information into EXIF
            out_exif = Image.Exif()
            
            spoof_make = settings.get("make")
            spoof_model = settings.get("model")
            spoof_software = settings.get("software")
            spoof_datetime = settings.get("datetime") # Format: "YYYY:MM:DD HH:MM:SS"
            
            # Main EXIF
            if spoof_make:
                out_exif[271] = spoof_make
            if spoof_model:
                out_exif[272] = spoof_model
            if spoof_software:
                out_exif[305] = spoof_software
            if spoof_datetime:
                out_exif[306] = spoof_datetime
                
            # Exif Sub-IFD (for DateTimeOriginal)
            if spoof_datetime:
                exif_ifd = out_exif.get_ifd(0x8769)
                exif_ifd[36867] = spoof_datetime
                exif_ifd[36868] = spoof_datetime

            # GPS Spoofing
            spoof_gps = settings.get("gps") # dict with lat, lng, alt
            if spoof_gps and "lat" in spoof_gps and "lng" in spoof_gps:
                lat = float(spoof_gps["lat"])
                lng = float(spoof_gps["lng"])
                alt = float(spoof_gps.get("alt", 0.0))
                
                gps_ifd = out_exif.get_ifd(0x8825)
                
                # 1. GPSLatitudeRef
                gps_ifd[1] = 'N' if lat >= 0 else 'S'
                
                # 2. GPSLatitude (deg, min, sec rationals)
                lat_deg = int(abs(lat))
                lat_min_f = (abs(lat) - lat_deg) * 60
                lat_min = int(lat_min_f)
                lat_sec = (lat_min_f - lat_min) * 60
                gps_ifd[2] = (
                    float_to_rational(lat_deg),
                    float_to_rational(lat_min),
                    float_to_rational(lat_sec)
                )
                
                # 3. GPSLongitudeRef
                gps_ifd[3] = 'E' if lng >= 0 else 'W'
                
                # 4. GPSLongitude
                lng_deg = int(abs(lng))
                lng_min_f = (abs(lng) - lng_deg) * 60
                lng_min = int(lng_min_f)
                lng_sec = (lng_min_f - lng_min) * 60
                gps_ifd[4] = (
                    float_to_rational(lng_deg),
                    float_to_rational(lng_min),
                    float_to_rational(lng_sec)
                )
                
                # 5. GPSAltitudeRef & 6. GPSAltitude
                gps_ifd[5] = b'\x00' if alt >= 0 else b'\x01'
                gps_ifd[6] = float_to_rational(abs(alt))

        # Save to memory buffer
        out_io = io.BytesIO()
        
        # Pull ICC color profile if we want to preserve it
        save_kwargs = {}
        if keep_icc:
            icc_profile = img.info.get("icc_profile")
            if icc_profile:
                save_kwargs["icc_profile"] = icc_profile

        # Write EXIF if present
        if out_exif:
            save_kwargs["exif"] = out_exif
            
        # Keep original image formatting settings (JPEG quality, etc.)
        if original_format == "JPEG":
            save_kwargs["quality"] = 95
            save_kwargs["subsampling"] = 0  # 4:4:4 color subsampling
            
        img.save(out_io, format=original_format, **save_kwargs)
        out_io.seek(0)
        
        # Generate sanitized filename (e.g. photo_sanitized.jpg)
        base, ext = os.path.splitext(file.filename)
        sanitized_filename = f"{base}_secured{ext}"
        
        # Get correct MIME type
        mime_map = {
            "JPEG": "image/jpeg",
            "PNG": "image/png",
            "WEBP": "image/webp",
            "TIFF": "image/tiff"
        }
        mime_type = mime_map.get(original_format, file.mimetype)

        return send_file(
            out_io,
            mimetype=mime_type,
            as_attachment=True,
            download_name=sanitized_filename
        )

    except Exception as e:
        logger.error(f"Failed to sanitize image: {e}", exc_info=True)
        return jsonify({"error": f"Failed to sanitize image: {str(e)}"}), 500

if __name__ == '__main__':
    logger.info(f"[*] EXIF Forensic Sanitizer Backend starting on port {PORT}...")
    app.run(host="0.0.0.0", port=PORT, debug=False)
