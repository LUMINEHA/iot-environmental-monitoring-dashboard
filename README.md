# IoT Environmental Monitoring Dashboard

A Django web application that stores temperature and humidity readings from a
DHT11 sensor, detects out-of-range temperatures, manages incidents with
operator acknowledgements, and sends alerts by email, Telegram and WhatsApp.

> **Status:** academic project, web application complete and tested.
> The microcontroller firmware that sends sensor readings is **not yet included**
> in this repository (see [Known limitations](#known-limitations)).

<!-- TODO(Hajar): add a screenshot of the dashboard here: docs/dashboard.png -->

## Contents
- [Overview](#overview)
- [Architecture](#architecture)
- [Features](#features)
- [Technologies](#technologies)
- [Repository structure](#repository-structure)
- [Installation](#installation)
- [Configuration](#configuration)
- [REST API](#rest-api)
- [Incident logic](#incident-logic)
- [Testing](#testing)
- [Security](#security)
- [Known limitations](#known-limitations)
- [Future improvements](#future-improvements)
- [My contribution](#my-contribution)

## Overview

The system monitors a space that must stay within a configurable temperature
range (default **0 °C to 8 °C**). Every reading is stored. When a reading
leaves the range, the application:

1. opens an **incident** (or updates the open one: counter and maximum temperature),
2. sends **alerts** through every channel that is configured,
3. lets up to **three operators** acknowledge the incident with a comment,
4. closes the incident automatically when the temperature returns to the range.

<!-- TODO(Hajar): describe the real use case (e.g. which room or equipment was monitored and why). -->

## Architecture

```mermaid
flowchart LR
    S[DHT11 sensor] --> M[Microcontroller<br/>firmware not in repo]
    M -- "HTTP POST /api/post<br/>{temp, hum}" --> API

    subgraph Django["Django server (backend/)"]
        API[REST API<br/>Django REST Framework] --> L{Temperature<br/>in range?}
        L -- no --> I[(Open / update incident)]
        L -- yes --> C[(Close open incident)]
        API --> DB[(SQLite<br/>readings, incidents, users)]
        I --> A[Alert service]
        W[Web dashboard<br/>Chart.js pages] --> DB
    end

    A --> E[Email SMTP]
    A --> T[Telegram Bot API]
    A --> WA[WhatsApp via Twilio]
    U[Operators / Admin] --> W
```

## Features

| Feature | Description |
|---|---|
| Live dashboard | Latest temperature and humidity with time since last reading |
| History graphs | Temperature, humidity and combined charts with date filters |
| Incident management | Automatic open/close, counter of out-of-range readings, maximum temperature |
| Operator acknowledgement | Three operators can acknowledge an incident and add a comment |
| Incident archive | List and detail of closed incidents |
| Data export | Sensor data as CSV or JSON (date filter), incidents as CSV |
| Multi-channel alerts | Email (SMTP), Telegram, WhatsApp (Twilio); each one optional |
| Authentication | Login required for all pages and API endpoints |
| Admin panel (`/panel/`) | Staff users create operator accounts and delete incidents |

The user interface is in French.

## Technologies

- **Backend:** Python, Django 5.2 LTS, Django REST Framework
- **Database:** SQLite
- **Frontend:** HTML templates, CSS, JavaScript, Chart.js
- **Alerts:** SMTP email, Telegram Bot API (`requests`), Twilio WhatsApp API
- **Configuration:** environment variables with `python-decouple`
- **CI:** GitHub Actions (Python 3.11, 3.12, 3.13)

## Repository structure

```
.
├── backend/
│   ├── manage.py
│   ├── projet/            # Django project settings and root URLs
│   ├── DHT/               # Main app: models, REST API, views, alerts, tests
│   │   ├── api.py         # Sensor ingestion, incident logic, alerts
│   │   ├── views.py       # Dashboard pages, exports, login, admin panel
│   │   ├── utils.py       # Telegram and WhatsApp helpers
│   │   ├── models.py      # Dht11 reading, Incident, OperatorProfile
│   │   └── tests.py       # Automated tests
│   ├── templates/         # HTML pages
│   └── static/            # CSS and JavaScript
├── .github/workflows/     # Continuous integration
├── .env.example           # Configuration template (no secrets)
└── requirements.txt
```

## Installation

Requirements: Python 3.11 or newer, Git.

```bash
git clone https://github.com/LUMINEHA/iot-environmental-monitoring-dashboard.git
cd iot-environmental-monitoring-dashboard

python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

Create your configuration file and generate a secret key:

```bash
cp .env.example .env        # Windows: copy .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Paste the generated key as `DJANGO_SECRET_KEY` in `.env`, then:

```bash
cd backend
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open http://127.0.0.1:8000 and log in.

## Configuration

All settings are read from environment variables or from the `.env` file.
See [.env.example](.env.example) for the full list.

| Variable | Purpose | Default |
|---|---|---|
| `DJANGO_SECRET_KEY` | Django cryptographic key (**required**) | none |
| `DJANGO_DEBUG` | Debug mode | `False` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names | `localhost,127.0.0.1` |
| `TEMP_MIN_OK` / `TEMP_MAX_OK` | Acceptable temperature range (°C) | `0` / `8` |
| `EMAIL_*`, `ALERT_EMAIL_RECIPIENTS` | SMTP alerts | console output |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Telegram alerts | disabled |
| `TWILIO_*`, `WHATSAPP_RECIPIENT` | WhatsApp alerts | disabled |

An alert channel without credentials is skipped. It never blocks the storage
of a reading.

## REST API

All endpoints require an authenticated session.

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/post` | Store a reading: `{"temp": 5.2, "hum": 60}` |
| `GET` | `/api/?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD` | List readings |
| `GET` | `/latest/` | Latest reading |
| `GET` | `/incident/status/` | Current open incident |
| `POST` | `/incident/update/` | Operator acknowledgement: `{"op": 1, "ack": true, "comment": "..."}` |
| `GET` | `/export/csv/`, `/export/json/`, `/incident/export/csv/` | Data exports |

## Incident logic

```mermaid
stateDiagram-v2
    [*] --> Normal
    Normal --> IncidentOpen: reading < MIN or > MAX<br/>create incident, send alerts
    IncidentOpen --> IncidentOpen: reading out of range<br/>counter + 1, update max, send alerts
    IncidentOpen --> Normal: reading back in range<br/>close incident (end time)
```

The limits themselves are inside the range: 0 °C and 8 °C are normal readings.

## Testing

```bash
cd backend
python manage.py test DHT
```

**Result (local run, Windows, Python 3.13, Django 5.2.20): 25 tests, all passing.**

| Area | What is verified |
|---|---|
| Access control | Pages, API and latest reading require login; non-staff users cannot open the admin panel |
| Incident logic | Open, update (counter, max), close, lower limit, boundary values |
| Alerts | Email, Telegram and WhatsApp triggered out of range; no email without recipient; a failing channel does not lose the reading; a non-UTF-8 console does not break alerts |
| Operators | Acknowledgement saved; rejected without open incident; CSRF token required and sent by the dashboard script |
| Exports | Sensor CSV, JSON with date filter, incident CSV |
| Admin panel | Staff login reaches the panel; operator creation; incident deletion |

External services (Telegram, Twilio) are mocked in tests: no real message is sent.

Manual check in a browser (local demo data): login redirect, admin panel,
dashboard values and operator acknowledgement (`POST /incident/update/` → 200).

## Security

- No credentials in the source code: everything comes from `.env`, which Git ignores.
- `DEBUG` is off and `ALLOWED_HOSTS` is restricted unless configured otherwise.
- Database files, bytecode and IDE folders are excluded by `.gitignore`.
- CSRF protection is active for all browser requests.

## Known limitations

- **Firmware not included.** The microcontroller code that reads the DHT11 and posts
  readings is not in this repository yet.
- **Sensor authentication.** `/api/post` requires a logged-in Django session, which is
  impractical for a microcontroller. A token or API-key authentication for devices is needed.
- **Threshold shown in the dashboard.** `static/js/dashboard.js` uses 2 °C as the lower
  limit while the server uses `TEMP_MIN_OK` (default 0 °C).
- **Invalid date filters** (for example `start_date=abc`) cause a server error instead of
  a validation message.
- **Fixed number of operators.** The incident model has three operator slots.
- **SQLite and development server.** Not configured for production deployment.

## Future improvements

- Add the firmware and wiring diagram.
- Token authentication for sensor devices.
- Serve the temperature range to the dashboard from the server.
- Replace the three fixed operator slots with a related acknowledgement model.
- Production deployment (PostgreSQL, Gunicorn, HTTPS).

## My contribution

<!-- TODO(Hajar): state clearly what you built yourself and, if this was a team project,
who else contributed and what they did. -->

## Author

**Hajar**, Embedded Systems, Computer Science and Networks, ENSA Oujda, Morocco.
GitHub: [@LUMINEHA](https://github.com/LUMINEHA)
