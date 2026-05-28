"""Transactional email service via Resend REST API."""
import httpx
from app.config import settings


RESEND_API_URL = "https://api.resend.com/emails"


async def send_welcome_email(to_email: str, full_name: str) -> bool:
    first_name = full_name.split()[0] if full_name else "there"
    html = f"""
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Welcome to SoundInked</title>
</head>
<body style="margin:0;padding:0;background:#0f0f13;font-family:'Segoe UI',system-ui,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#0f0f13;padding:48px 16px;">
    <tr>
      <td align="center">
        <table width="560" cellpadding="0" cellspacing="0" style="background:#1a1a24;border:1px solid #2a2a3a;border-radius:16px;overflow:hidden;max-width:560px;width:100%;">
          <!-- Header -->
          <tr>
            <td style="background:linear-gradient(135deg,#6c47ff 0%,#4f8aff 100%);padding:40px 40px 32px;text-align:center;">
              <div style="width:56px;height:56px;background:rgba(255,255,255,0.15);border-radius:14px;display:inline-flex;align-items:center;justify-content:center;margin-bottom:16px;">
                <span style="font-size:28px;">🎙️</span>
              </div>
              <h1 style="margin:0;color:#ffffff;font-size:26px;font-weight:700;letter-spacing:-0.5px;">Welcome to SoundInked</h1>
              <p style="margin:8px 0 0;color:rgba(255,255,255,0.75);font-size:15px;">Your audio, transformed into intelligence</p>
            </td>
          </tr>
          <!-- Body -->
          <tr>
            <td style="padding:36px 40px;">
              <p style="margin:0 0 20px;color:#e0e0f0;font-size:16px;line-height:1.6;">Hey {first_name} 👋</p>
              <p style="margin:0 0 20px;color:#c0c0d8;font-size:15px;line-height:1.7;">
                Your account is confirmed and ready to go. SoundInked turns your audio recordings into transcripts, summaries, and AI-powered insights — in minutes.
              </p>
              <!-- Feature pills -->
              <table width="100%" cellpadding="0" cellspacing="0" style="margin:28px 0;">
                <tr>
                  <td style="padding:4px;">
                    <table cellpadding="0" cellspacing="0" style="background:#23233a;border:1px solid #2e2e4a;border-radius:10px;width:100%;">
                      <tr>
                        <td style="padding:14px 18px;color:#a78bfa;font-size:20px;width:44px;">🎯</td>
                        <td style="padding:14px 18px 14px 0;">
                          <div style="color:#e0e0f0;font-size:14px;font-weight:600;margin-bottom:2px;">Accurate Transcription</div>
                          <div style="color:#888;font-size:13px;">Industry-leading accuracy with speaker detection</div>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
                <tr>
                  <td style="padding:4px;">
                    <table cellpadding="0" cellspacing="0" style="background:#23233a;border:1px solid #2e2e4a;border-radius:10px;width:100%;">
                      <tr>
                        <td style="padding:14px 18px;color:#60a5fa;font-size:20px;width:44px;">🧠</td>
                        <td style="padding:14px 18px 14px 0;">
                          <div style="color:#e0e0f0;font-size:14px;font-weight:600;margin-bottom:2px;">AI Summaries & Insights</div>
                          <div style="color:#888;font-size:13px;">Key points, action items, and smart cards</div>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
                <tr>
                  <td style="padding:4px;">
                    <table cellpadding="0" cellspacing="0" style="background:#23233a;border:1px solid #2e2e4a;border-radius:10px;width:100%;">
                      <tr>
                        <td style="padding:14px 18px;color:#34d399;font-size:20px;width:44px;">⚡</td>
                        <td style="padding:14px 18px 14px 0;">
                          <div style="color:#e0e0f0;font-size:14px;font-weight:600;margin-bottom:2px;">5 Free Credits Waiting</div>
                          <div style="color:#888;font-size:13px;">Start transcribing right now, no card needed</div>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
              <!-- CTA -->
              <table width="100%" cellpadding="0" cellspacing="0" style="margin:32px 0 8px;">
                <tr>
                  <td align="center">
                    <a href="{settings.FRONTEND_URL}/transcripts"
                       style="display:inline-block;background:linear-gradient(135deg,#6c47ff,#4f8aff);color:#ffffff;font-size:15px;font-weight:700;text-decoration:none;padding:14px 36px;border-radius:10px;letter-spacing:0.2px;">
                      Start Transcribing →
                    </a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <!-- Footer -->
          <tr>
            <td style="padding:20px 40px 32px;border-top:1px solid #2a2a3a;text-align:center;">
              <p style="margin:0;color:#555;font-size:12px;line-height:1.6;">
                You're receiving this because you created a SoundInked account.<br/>
                © 2025 SoundInked · <a href="{settings.FRONTEND_URL}/privacy" style="color:#6c47ff;text-decoration:none;">Privacy</a> · <a href="{settings.FRONTEND_URL}/terms" style="color:#6c47ff;text-decoration:none;">Terms</a>
              </p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>
"""
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                RESEND_API_URL,
                headers={
                    "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": f"SoundInked <{settings.RESEND_FROM_EMAIL}>",
                    "to": [to_email],
                    "subject": "Welcome to SoundInked 🎙️",
                    "html": html,
                },
            )
            resp.raise_for_status()
            return True
    except Exception as e:
        print(f"[email] Failed to send welcome email to {to_email}: {e}")
        return False
