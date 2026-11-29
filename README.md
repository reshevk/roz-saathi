# Roz Saathi

**A caring voice, every day.**

Roz Saathi is a bilingual, voice-first daily check-in prototype designed to help older adults and family members stay connected when they live apart.

- **Theme:** Healthcare Access
- **Languages:** Hindi and English
- **Technology:** Python, Flask, SQLite, HTML, CSS, JavaScript, Docker Compose, Gunicorn

## Features

- Family dashboard showing check-in activity and alerts.
- Individual family member profiles and preferred reminder times.
- Hindi and English check-in questions.
- Browser-based speech synthesis and optional speech recognition.
- Tap-to-answer fallback when voice recognition is unavailable.
- Check-in history for family members.
- Alerts for missed check-ins, medicine responses, meal responses, and wellbeing concerns.
- Alert filters and persistent review status.
- Account registration, login, logout, and password change.
- Forgot-password and password-reset flow.
- User-specific family data and authentication.
- Responsive interface for desktop and mobile screens.

## Run with Docker

**Requirements:** Docker Desktop or Docker Engine with the Docker Compose plugin.

```bash
git clone https://github.com/YOUR-USERNAME/roz-saathi.git
cd roz-saathi
docker compose up --build
```

Open:

http://localhost:5000

SQLite data is stored in a named Docker volume called `roz_saathi_data`, so it persists across container restarts.

To stop the application:

```bash
docker compose down
```

To stop the application and remove its database volume:

```bash
docker compose down -v
```

**Note:** Removing the volume permanently deletes the database stored in it.

## Run locally without Docker

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Open:

http://127.0.0.1:5001

The application creates its SQLite database in the `data/` directory.

## Demo walkthrough

1. Register a family account.
2. Log in and open the dashboard.
3. Add a family member using fictional demonstration details.
4. Start a demo check-in.
5. Select Hindi or English.
6. Answer the meal, medicine, and wellbeing questions.
7. Save the check-in and review the dashboard.
8. Open Alerts, filter the alerts, and mark an alert as reviewed.
9. Open Account to demonstrate account settings.

## Demo and telephony limitations

**This version is a browser-based prototype. It does not place real telephone calls or send SMS messages or emails.**

The check-in experience is simulated in the browser. Browser speech features are optional enhancements and do not constitute a telephone service.

A future telephony integration could connect to a provider such as Twilio or another suitable service. That would require provider credentials, consent, secure callback endpoints, scheduling, failure handling, and cost controls.

## API endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/summary` | Dashboard summary |
| POST | `/api/people` | Add a family member |
| POST | `/api/checkins` | Save a check-in |
| GET | `/api/history/<person_id>` | Retrieve check-in history |
| GET | `/health` | Application health check |

## Privacy and safety

Roz Saathi is a **check-in aid, not an emergency service, medical device, or substitute for human care**.

- A positive response does not prove that someone has eaten or taken medication.
- A missed check-in should prompt a family member to follow up.
- Obtain informed agreement before collecting someone's information.
- Use fictional data for public demonstrations.
- Do not rely on this prototype for urgent alerts or emergency response.
- Production use requires additional security, privacy, backup, and data-retention safeguards.

## Project structure

```text
roz-saathi/
├── app.py
├── wsgi.py
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .env.example
├── .gitignore
├── README.md
├── data/
├── static/
│   ├── app.js
│   └── styles.css
└── templates/
    ├── index.html
    ├── account.html
    ├── register.html
    ├── login.html
    ├── forgot_password.html
    ├── reset_password.html
    └── alerts.html
```

## Project status

Roz Saathi is currently a working prototype. Real automated calling, SMS/email delivery, scheduled call retries, and emergency escalation are not implemented.

The project is intended to demonstrate a potential approach to improving everyday communication between older adults and their families.