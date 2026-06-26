# Digital Image EXIF Forensic Sanitizer 🛡️🖼️

A premium, interactive metadata removal and analysis web application. It parses, displays, strips, or spoofs EXIF/GPS telemetry in digital images.

🔗 **Live Demo:** [https://exif-sanitizer.vercel.app](https://exif-sanitizer.vercel.app)

---

## 🛠️ Features

- **EXIF Telemetry Inspection:** Parses and renders visual metadata trees including Camera profiles, GPS markers, Capture conditions, and Software signatures.
- **Quick Wipe Protocol:** Instantly strips all metadata headers (EXIF, GPS, timestamps, camera profiles, software traces) with zero file retention on the backend.
- **Selective Strip:** Allows surgical removal of specific categories (e.g., coordinates only, keeping image color space profiles).
- **Decoy GPS Spoofing:** Embeds false coordinate records into standard photo headers to obscure real locations.
- **Interactive Map:** Automatically plots image coordinate markers on an interactive Leaflet.js map directly in the browser when location data is detected.

---

## 🚀 Setup

### Prerequisites

- [Node.js](https://nodejs.org/) (for serving or deploying the frontend)
- [Python 3.8+](https://www.python.org/) (for backend services if run locally)

### Running the Frontend Locally

The frontend is a static page with zero compilation requirements. You can serve the `frontend/` directory with any HTTP utility:

```bash
cd frontend
python -m http.server 8000
```

Open your browser and navigate to `http://localhost:8000`.

### Running the Backend locally

1. Navigate to the root directory and set up a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate # On Windows: .venv\Scripts\activate
   ```
2. Install the backend dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Launch the API host:
   ```bash
   python server.py
   ```
