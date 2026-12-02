# BorderVision AI – End-to-End Intelligent Video Analytics Platform

An academic computer-vision platform for intelligent video analytics using existing CCTV-style video sources. BorderVision AI combines object detection, multi-object tracking, restricted-zone monitoring, virtual line crossing, alerts, incidents, analytics, reporting, authentication, RBAC, audit logging, and simulated multi-camera live monitoring in a single web application.

> **Academic prototype notice:** This is a university project and not a certified security, military, or law-enforcement system. It performs **no facial recognition and no identity recognition**. The system reasons only about object classes and temporary tracking IDs.

---

## Key Features

- YOLO-based object detection
- Fine-tuned YOLO11n model for project-specific video
- ByteTrack multi-object tracking
- Persistent track IDs
- Restricted-zone monitoring
- Zone ENTER/EXIT events
- Virtual line crossing with A→B / B→A direction
- Real-time alert generation
- Incident management
- Evidence snapshots
- Analytics dashboard
- JSON / CSV / PDF reports
- Recorded-video analysis
- Simulated multi-camera live monitoring
- RTSP / HTTP MJPEG / webcam camera architecture
- Camera reconnect and failure isolation
- Authentication and session management
- Role-based access control
- Password hashing with scrypt
- Encrypted camera credentials
- Append-only audit log
- Health/readiness endpoints
- Request IDs and safe error handling
- Production hardening and watchdog monitoring
- Responsive React frontend
- Seven UI themes

---

# Project Status

| Milestone | Feature | Status |
|---|---|---|
| 1 | Project skeleton, API, database, dashboard | Done |
| 2 | Video upload, validation, storage, playback | Done |
| 3 | YOLO object detection and annotated output | Done |
| 4 | ByteTrack multi-object tracking | Done |
| 5 | Restricted-zone monitoring | Done |
| 6 | Virtual line crossing | Done |
| 7 | BorderVision UI and themes | Done |
| 8 | Alerts and incident management | Done |
| 9 | Advanced analytics, comparison and reports | Done |
| 10 | Live and multi-camera operations | Done |
| 11 | Production hardening | Done |
| 12 | Authentication, RBAC, audit, encrypted credentials and final QA | Done |

---

# Technology Stack

### Backend

- Python
- FastAPI
- SQLAlchemy
- Pydantic
- OpenCV
- Ultralytics YOLO
- ByteTrack
- SQLite
- pytest
- Uvicorn

### Frontend

- React
- Vite
- Tailwind CSS
- JavaScript
- Recharts

### Computer Vision

- YOLO11n
- ByteTrack
- OpenCV
- Bounding-box geometry
- Zone monitoring
- Line-crossing detection

### Reporting

- JSON
- CSV
- PDF
- ReportLab

---

# Architecture

```text
frontend/
    React + Vite + Tailwind
    UI, dashboards, analytics and user interaction

backend/
    app/
        api/
        core/
        models/
        schemas/
        services/
        database/

    cv/
        detector
        tracker
        zone_monitor
        line_monitor
        geometry
        annotate
        video_writer
        pipeline

data/
    runtime videos
    analysis results
    event snapshots
    SQLite database

models/
    bordervision_yolo11n.pt

scripts/
    model download
    administration
    benchmarking
    live-camera simulation
    validation
```

### Dependency direction

```text
Frontend
   ↓
API
   ↓
Services
   ↓
Computer Vision
```

The `cv/` layer is kept independent from the database and frontend.

---

# Detection Model

The production application uses a **fine-tuned YOLO11n model**:

```text
models/bordervision_yolo11n.pt
```

The model was fine-tuned using manually annotated project-specific frames.

### Detection classes

```text
0 → person
1 → car
2 → motorcycle
3 → bus
4 → truck
```

The model is used for frame-level object detection and provides bounding boxes, class labels and confidence scores.

---

# Model Fine-Tuning

A project-specific dataset was created from the original project video.

### Dataset

```text
Total manually annotated frames: 150
Training frames:                 120
Validation frames:                30
Classes:                           5
Image size:                     640
Epochs:                           40
Batch size:                        2
Device:                          CPU
```

The original frames were manually annotated with bounding boxes and class labels.

The fine-tuned model is:

```text
bordervision_eval/runs/yolo11n_correct/weights/best.pt
```

The production copy is stored as:

```text
models/bordervision_yolo11n.pt
```

---

# Detection Evaluation

The final detection evaluation was performed against **150 manually annotated ground-truth frames**.

Ground truth was created manually from the original video. Model predictions were matched against ground-truth boxes using an IoU threshold of `0.50`.

### Final operating point

```text
Confidence threshold: 0.25
IoU matching threshold: 0.50
Image size: 640
Model: fine-tuned YOLO11n
```

### Results

| Metric | Result |
|---|---:|
| Precision | **84.03%** |
| Recall | **77.52%** |
| F1 Score | **80.65%** |
| Mean IoU | **78.28%** |
| True Positives | **600** |
| False Positives | **114** |
| False Negatives | **174** |

These results are measured on the 150-frame manually annotated evaluation set and should not be interpreted as a benchmark for all CCTV environments.

### Per-class results at confidence 0.25

| Class | Precision | Recall | F1 |
|---|---:|---:|---:|
| Person | 83.4% | 70.0% | 76.1% |
| Car | 84.2% | 85.6% | 84.9% |
| Bus | 88.2% | 93.8% | 90.9% |
| Motorcycle | N/A | N/A | N/A |
| Truck | N/A | 0% | N/A |

Motorcycle had no ground-truth instances in the evaluation frames, while the truck class had too few examples for a reliable performance estimate.

---

# Evaluation Metric Definitions

### Precision

Measures how many predicted objects were actually correct.

```text
Precision = TP / (TP + FP)
```

Final result:

```text
84.03%
```

### Recall

Measures how many actual objects were successfully detected.

```text
Recall = TP / (TP + FN)
```

Final result:

```text
77.52%
```

### F1 Score

Harmonic mean of precision and recall.

```text
F1 = 2 × Precision × Recall / (Precision + Recall)
```

Final result:

```text
80.65%
```

### IoU

Intersection over Union measures the overlap between a predicted bounding box and its ground-truth bounding box.

```text
IoU = Intersection Area / Union Area
```

The evaluation used:

```text
IoU threshold = 0.50
```

---

# Object Detection Pipeline

```text
Video Frame
     ↓
Fine-tuned YOLO11n
     ↓
Bounding Boxes
     ↓
Class + Confidence
     ↓
Confidence Filtering
     ↓
ByteTrack
     ↓
Tracked Objects
     ↓
Zone / Line Monitoring
     ↓
Events
     ↓
Alerts
     ↓
Analytics / Reports
```

---

# Multi-Object Tracking

ByteTrack is used to maintain object tracks across consecutive frames.

Each detected object receives a temporary track ID such as:

```text
person #12
car #4
```

The system stores:

- Track ID
- Object class
- Confidence
- Bounding box
- Center point
- Bottom-center reference point
- First-seen frame
- Last-seen frame
- Track state
- Trail

The tracking ID is **not an identity** and is not used for facial or person re-identification.

---

# Ground Reference Point

For zone and line monitoring, BorderVision AI uses the **bottom-center of the bounding box** as the object's reference point.

```text
        Bounding Box
     ┌──────────────┐
     │              │
     │    Object    │
     │              │
     └──────●───────┘
            ↑
      bottom-center
```

This provides an approximate point where the object touches the ground.

---

# Restricted Zones

Operators can draw polygonal restricted zones directly on the video frame.

Supported operations include:

- Create zone
- Rename zone
- Reshape zone
- Enable / disable zone
- Delete zone
- Monitor occupancy
- Detect ENTER events
- Detect EXIT events

Zone events are generated using the tracked object's bottom-center reference point.

The system uses consecutive-frame confirmation to reduce event flickering caused by detector or tracker noise.

---

# Virtual Line Crossing

Operators can create a virtual line using two points:

```text
A --------------------> B
```

The system detects crossings and records direction:

```text
A → B
B → A
```

The crossing calculation uses the movement of the tracked object's reference point and finite line-segment intersection rather than simply checking which side of an infinite line the object occupies.

---

# Alerts and Incidents

The alert architecture follows:

```text
CV Event
    ↓
Rule
    ↓
Alert
    ↓
Incident
```

Examples include:

- Restricted-zone entry
- Restricted-zone exit
- Line crossing

Alerts have a lifecycle:

```text
new
 ↓
acknowledged
 ↓
resolved
```

Resolved alerts can also be reopened.

Evidence can include:

- Source video
- Annotated video
- Video timestamp
- Object class
- Track ID
- Zone or line
- Event metadata
- Evidence snapshot

---

# Analytics

The analytics module calculates statistics from stored analysis data.

### Detection

- Total detections
- Detections by class
- Detections per frame
- Maximum detections in a frame
- Class distribution

### Tracking

- Unique tracks
- Tracks by class
- Track duration
- Average active tracks
- Maximum active tracks

### Zones

- Entries
- Exits
- Entry/exit ratio
- Peak occupancy
- Class-wise activity

### Lines

- Total crossings
- A→B crossings
- B→A crossings
- Class-wise crossings

### Alerts

- Alert count
- Severity
- Status
- Type
- Zone
- Line
- Acknowledgement / resolution information

### Performance

- FPS
- Processing time
- Number of frames
- Video duration
- Resolution
- Model
- Inference settings

---

# Reporting

BorderVision AI can generate reports in:

```text
JSON
CSV
PDF
```

Reports include:

- Executive summary
- Detection analysis
- Tracking analysis
- Zone analysis
- Line-crossing analysis
- Alert analysis
- Incident analysis
- Performance
- Configuration
- Key findings
- Limitations
- Evidence snapshots

CSV export also neutralizes cells beginning with spreadsheet formula characters such as:

```text
=
+
-
@
```

---

# Live and Multi-Camera Monitoring

BorderVision AI supports a multi-camera architecture for:

- RTSP cameras
- HTTP MJPEG cameras
- Local webcams
- Simulated cameras

A simulated camera uses an uploaded video as its source.

The live architecture is:

```text
Camera
   ↓
Capture Worker
   ↓
Frame Buffer
   ↓
Detection
   ↓
Tracking
   ↓
Zones / Lines
   ↓
Events
   ↓
Alerts
   ↓
Live Monitoring
```

Each camera has an independent processing worker.

A newer frame replaces an unread frame in the one-frame buffer to keep memory usage and latency bounded.

---

# Live Camera Simulator

Because physical CCTV/RTSP infrastructure was not available for the academic project, the live-camera system was validated using independent simulator processes.

The simulator:

- Reads recorded video
- Exposes it through authenticated HTTP MJPEG
- Simulates separate cameras
- Supports different playback offsets
- Allows disconnect/reconnect testing

This validates the platform's concurrency, isolation and recovery behaviour.

It does **not** prove real-world detection accuracy across different camera scenes.

---

# Live Camera Validation

Testing was performed on a CPU-only machine with:

```text
CPU: 2 vCPU
RAM: 8 GB
GPU: None
YOLO: YOLO11n
Image size: 320
Tracking: Enabled
Zone: Enabled
Line: Enabled
FPS cap: 8 FPS/camera
```

### Simultaneous camera results

| Cameras | Per-camera FPS | Aggregate FPS | Approx. Latency |
|---:|---:|---:|---:|
| 1 | 7.99 | 7.99 | 78 ms |
| 2 | 7.99–8.00 | 15.99 | 78 ms |
| 3 | 7.88–7.98 | 23.80 | 79–82 ms |
| 4 | 7.98–7.99 | 31.94 | 78–86 ms |
| 6 | 5.77–5.80 | 34.77 | ~222 ms |

The tested reliable operating point on this machine was **4 simultaneous cameras at the 8 FPS cap**.

At 6 cameras, the shared CPU model became saturated, resulting in lower per-camera FPS and increased latency.

---

# Runtime Performance

The final project runtime was also measured on the original high-resolution project video.

### Runtime video

```text
Resolution: 3840 × 2160
FPS:        ~59.94
Frames:     1142
Model:      Fine-tuned YOLO11n
Device:     CPU
Inference size: 640
Confidence: 0.25
Tracking:   ByteTrack
```

Measured runtime:

```text
~17.3 FPS
~37 ms/frame YOLO inference
~1 ms/frame ByteTrack
```

Performance depends on:

- CPU
- Video resolution
- Number of objects
- Model size
- Inference size
- Tracking
- Frame skipping

These measurements are machine-specific and are not a general real-time performance guarantee.

---

# Authentication and RBAC

Every protected API route requires an authenticated session except health and authentication routes.

Supported roles:

```text
Admin
Operator
Analyst
Viewer
Demo Viewer
```

### Permission model

| Permission | Admin | Operator | Analyst | Viewer | Demo Viewer |
|---|:-:|:-:|:-:|:-:|:-:|
| View analytics/results/status | Yes | Yes | Yes | Yes | Yes |
| View live frames/evidence | Yes | Yes | Yes | Yes | No |
| Export reports | Yes | Yes | Yes | No | No |
| Upload/run analysis/manage zones/lines | Yes | Yes | No | No | No |
| Manage cameras | Yes | No | No | No | No |
| Manage users/audit log | Yes | No | No | No | No |

The server enforces permissions. Frontend permission hiding is only a usability feature.

---

# Security

Implemented security features include:

- Password hashing using scrypt
- Session-based authentication
- HttpOnly cookies
- SameSite cookie protection
- CSRF protection for cookie-authenticated writes
- Session expiration
- Failed-login throttling
- Account lockout
- Role-based authorization
- Audit logging
- Encrypted camera credentials
- Secret separation through environment variables
- Request IDs
- Safe JSON error responses
- Request body size limits
- Camera URL scheme restrictions

Camera credentials are encrypted at rest using Fernet with a key derived from `SECRET_KEY`.

---

# Production Hardening

The system includes:

- Startup configuration validation
- Health endpoint
- Readiness endpoint
- Camera watchdog
- Camera restart limits
- Inference timeout handling
- Request ID propagation
- Slow-request logging
- SQLite WAL mode
- Busy timeout
- Storage cleanup
- Snapshot cache limits
- Graceful shutdown
- Recovery of interrupted live sessions

---

# Final Testing

The final M12 release was tested using:

### Backend

```text
622 tests passed
```

### Frontend

```text
292 tests passed
```

### Browser E2E

```text
44 / 44 checks passed
```

The browser tests used:

- Real backend
- Real YOLO model
- Simulated cameras
- All seven themes
- Responsive layouts
- Authentication
- RBAC
- Session revocation
- Audit logging
- Camera monitoring
- Evidence
- Live monitoring

### API Regression

```text
25 / 25 checks passed
```

### Production Build

```text
Passed
```

---

# Project Validation Summary

The project was validated at multiple levels:

```text
Unit Tests
     ↓
Integration Tests
     ↓
API Regression
     ↓
Browser E2E
     ↓
Real YOLO Model
     ↓
Real Video Processing
     ↓
Simulated Multi-Camera Testing
     ↓
Soak / Recovery Testing
```

The final release therefore includes both automated software testing and real model/video execution.

---

# Dataset and Evaluation Limitations

The detection evaluation uses **150 manually annotated frames** from the project video.

This is sufficient for a project-level evaluation, but it is not a large benchmark dataset.

The evaluation should not be interpreted as representative of:

- Different camera locations
- Different lighting conditions
- Night-time surveillance
- Severe weather
- Different camera angles
- Different countries or environments
- Different CCTV hardware
- Large-scale deployment

A larger and more diverse manually annotated dataset would provide a stronger evaluation.

---

# Important Limitations

### Computer Vision

- The model is trained on a relatively small project-specific dataset.
- Detection performance depends on camera angle, lighting, object size and occlusion.
- Track IDs are not real identities.
- Track fragmentation can cause unique-track counts to overestimate actual objects.
- No facial recognition is implemented.
- No person re-identification is implemented.
- No perspective or ground-plane calibration is implemented.

### Live Monitoring

- Physical RTSP cameras were not validated end-to-end.
- Physical webcams were not validated end-to-end.
- Live monitoring uses API polling rather than WebSocket push.
- Simulated cameras use recorded footage and therefore do not represent varied real-world scenes.

### Security

- MFA is not implemented.
- There is no automated e-mail invitation system.
- Session throttling and session caching are process-local.
- There is no automated audit-log retention policy.
- No formal penetration test has been performed.
- Production deployment should use HTTPS and set:

```env
COOKIE_SECURE=true
```

Public registration should normally remain disabled:

```env
ALLOW_PUBLIC_REGISTRATION=false
```

### Infrastructure

- Current evaluation was CPU-only.
- GPU acceleration has not been benchmarked in this project.
- SQLite is appropriate for this academic prototype but a production deployment would benefit from a production database architecture.

---

# Repository Structure

```text
bordervision-ai/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   ├── cv/
│   │   ├── database/
│   │   ├── models/
│   │   ├── schemas/
│   │   └── services/
│   │
│   ├── tests/
│   ├── requirements.txt
│   └── requirements-dev.txt
│
├── frontend/
│   ├── src/
│   ├── tests/
│   ├── package.json
│   └── vite.config.*
│
├── models/
│   └── bordervision_yolo11n.pt
│
├── scripts/
│   ├── create_admin.py
│   ├── download_model.py
│   ├── benchmark_cpu.py
│   ├── validate_tracking.py
│   ├── validate_live.py
│   ├── camera_simulator.py
│   └── ...
│
├── data/
│   ├── videos/
│   ├── analyses/
│   └── events/
│
├── .env.example
├── .gitignore
└── README.md
```

Generated runtime data, databases, uploaded videos, analysis outputs, evaluation workspaces and secrets are excluded from Git through `.gitignore`.

---

# Setup

## Requirements

Recommended:

```text
Python 3.11+
Node.js 20+
Git
```

The project was developed and tested on Windows with Python 3.12 and Node.js 24.

---

## 1. Clone the repository

```bash
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd bordervision-ai
```

---

## 2. Create the environment

### Windows

```cmd
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
cd ..
```

### Linux / macOS

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cd ..
```

---

# Model Setup

The production fine-tuned model is included in:

```text
models/bordervision_yolo11n.pt
```

Therefore, the normal project setup does **not** require downloading a pretrained YOLO model.

The model path should be configured through `.env`:

```env
MODEL_PATH=models/bordervision_yolo11n.pt
CONFIDENCE_THRESHOLD=0.25
IOU_THRESHOLD=0.5
```

Copy the example environment file:

```cmd
copy .env.example .env
```

Then review the configuration before starting the application.

> Never commit `.env`. It may contain secrets and deployment-specific configuration.

---

# Start the Backend

From the project root:

```cmd
cd backend
.venv\Scripts\activate
uvicorn app.main:app --reload
```

The backend runs on:

```text
http://localhost:8000
```

---

# Start the Frontend

Open a second terminal:

```cmd
cd frontend
npm install
npm run dev
```

The frontend normally runs on:

```text
http://localhost:5173
```

---

# Create the First Admin

If an admin user has not been created, use:

```cmd
cd backend
python scripts/create_admin.py
```

The script securely prompts for the username and password.

Alternatively, a bootstrap admin can be configured temporarily through environment variables.

After the first administrator is created, bootstrap credentials should be removed.

---

# Run Tests

## Backend

```cmd
cd backend
.venv\Scripts\python -m pytest -q
```

Expected final validation:

```text
622 passed
```

## Frontend

```cmd
cd frontend
npm test
```

Expected final validation:

```text
292 passed
```

The repository also contains real-model tests. They use the actual YOLO model when the model weights are available.

---

# Development Notes

The following directories/files are intentionally excluded from Git:

```text
.env
backend/.venv/
__pycache__/
.pytest_cache/
node_modules/
frontend/dist/
data/*.db
data/videos/*
data/analyses/*
data/events/*
runs/
bordervision_eval/
```

The final production model is intentionally included:

```text
models/bordervision_yolo11n.pt
```

---

# Academic Evaluation

The project demonstrates the integration of:

- Computer vision
- Deep learning
- Object detection
- Multi-object tracking
- Geometric event detection
- Backend API development
- Database integration
- React frontend development
- Authentication
- Role-based access control
- Security
- Analytics
- Reporting
- Automated testing
- Live-system simulation
- Production hardening

The project focuses on building a complete end-to-end platform rather than only training an object-detection model.

---

# Future Enhancements

Possible future improvements include:

1. GPU-accelerated inference
2. Larger and more diverse annotated datasets
3. Real RTSP/IP camera deployment
4. Physical webcam validation
5. WebSocket-based live updates
6. Multi-GPU inference
7. PostgreSQL or another production database
8. MFA / 2FA
9. Automated user invitations
10. Audit-log retention policies
11. Automated model retraining
12. More robust object re-identification research
13. Perspective and ground-plane calibration
14. Improved night-time and adverse-weather detection

---

# Conclusion

BorderVision AI provides a complete academic prototype for intelligent video analytics.

The system combines a fine-tuned YOLO11n detector, ByteTrack tracking, zone and line monitoring, event processing, alerts, incidents, analytics, reporting, simulated multi-camera monitoring, authentication, RBAC, audit logging and production hardening into one integrated platform.

Final validation demonstrates:

```text
Precision       84.03%
Recall          77.52%
F1 Score        80.65%
Mean IoU        78.28%

Backend Tests   622 passed
Frontend Tests  292 passed
Browser E2E     44/44 passed
API Regression  25/25 passed

Runtime         ~17.3 FPS
GPU             None
```

The system is intended as an academic proof-of-concept demonstrating how computer vision and full-stack engineering can be combined into an end-to-end intelligent video analytics platform.