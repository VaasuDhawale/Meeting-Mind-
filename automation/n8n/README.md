# Email automation with n8n

When a meeting analysis finishes, [n8n](https://n8n.io) emails the draft minutes to a reviewer. The participants get the PDF report only after the reviewer approves it. This is optional. MeetingMind works the same without it.

| Workflow | What it does |
| --- | --- |
| [Review and send minutes](workflows/meeting-review-and-send.json) | Emails the draft to the reviewer and waits up to 48 hours. **Approve** sends the PDF to the participants. **Decline** or no answer sends them nothing. |
| [Submit a recording](workflows/submit-recording.json) | Shows a web form and passes the recording to MeetingMind. The first workflow then sends the emails. |

The setup below uses a test inbox on your computer. No email reaches a real person.

## Set it up

You need [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) and the [local setup](../../README.md#local-setup) of MeetingMind. Run the commands in PowerShell from the root of the repository.

### 1. Start n8n and the test inbox

Start Docker Desktop first.

```powershell
docker compose -f docker-compose.n8n.yml up -d
```

Open [n8n](http://localhost:5678) and create the owner account. It exists only on this computer.

### 2. Import the workflows

```powershell
docker cp automation/n8n/workflows/. meetingmind-n8n:/tmp/workflows
docker exec meetingmind-n8n n8n import:workflow --separate --input=/tmp/workflows
```

### 3. Create the secret

The backend sends this secret with every meeting, and n8n rejects requests without it. The commands save it in `backend\.env`, which Git ignores, and copy it to the clipboard.

```powershell
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$secret = [BitConverter]::ToString($bytes).Replace('-', '').ToLower()
Add-Content backend\.env "`nN8N_WEBHOOK_URL=http://127.0.0.1:5678/webhook/meetingmind-completed`nN8N_WEBHOOK_SECRET=$secret"
Set-Clipboard $secret
```

### 4. Add the credentials and publish

Open **MeetingMind: review and send minutes** in n8n.

1. Open **Meeting completed** and create a new credential under **Credential for Header Auth**. Enter `X-MeetingMind-Secret` as the name, paste the secret as the value, and save. If your clipboard has changed, copy the secret from `backend\.env`.
2. Open **Ask the reviewer** and create a new credential under **Credential for SMTP**. Enter `mailpit` as the host and `1025` as the port, turn **SSL/TLS** off, leave the user and password empty, and save.
3. Open **Send minutes** and select the same SMTP credential.
4. Click **Publish**.

Then open **MeetingMind: submit a recording** and publish it too. It needs no credentials.

### 5. Try it

1. Restart the backend so that it reads the new settings.
2. Run the demo in the [dashboard](http://127.0.0.1:5173). The results page shows **Email automation: sent**.
3. Open the [test inbox](http://localhost:8025) and click **Approve** in the email. A second email with the PDF arrives.
4. Submit a recording with the [form](http://localhost:5678/form/meetingmind-recording). You can use `faculty_demo_meeting.mp4` and `faculty_demo_agenda.txt` from `backend\demo_data`.

## What the dashboard shows

"Sent" means that n8n received the meeting. It does not mean that the participants got an email. If no email arrives, look under **Executions** in n8n.

| Message | What to do |
| --- | --- |
| Could not connect to n8n | Start Docker Desktop, repeat the command from step 1 and wait about 20 seconds until n8n is ready. |
| HTTP 403 | The secret in n8n differs from the one in `backend\.env`. Paste the right one into the credential in n8n. |
| HTTP 404 | Publish the review workflow and check `N8N_WEBHOOK_URL`. |
| n8n did not answer | Check the inbox. The email may have been sent anyway. |

Then click **Send again**. If n8n already received the meeting, the reviewer gets a second email.

## Send real emails

1. Create a second SMTP credential with the details from your email provider. Select it in **Ask the reviewer** and **Send minutes**.
2. Enter the real addresses in the **Settings** node. Separate participants with commas.
3. Click **Publish** again.

The reviewer must open the email on this computer, because its links start with `http://localhost:5678`. Do not commit real addresses to this repository.

## Good to know

- **The backend must be running when the reviewer approves.** Otherwise n8n cannot get the PDF and sends nothing. Start the backend and click **Send again**.
- **After restarting the computer,** start Docker Desktop. n8n then starts by itself, and the test inbox is empty.
- **Importing again** replaces both workflows. Repeat step 4 and enter your addresses again.
- **Stored data:** n8n keeps each run of the review workflow, including the minutes, for 14 days.
- **Access:** n8n, the form and the test inbox can only be opened on this computer. The form has no login.
- **Turn it off:** remove the value of `N8N_WEBHOOK_URL` in `backend\.env` and restart the backend.
- **Stop n8n:** the first command keeps your workflows and account. The second one deletes them.

```powershell
docker compose -f docker-compose.n8n.yml down
```

```powershell
docker compose -f docker-compose.n8n.yml down -v
```
