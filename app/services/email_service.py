"""Transactional email service via Resend REST API."""
import logging

import httpx
from app.config import settings

logger = logging.getLogger(__name__)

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
<body style="margin:0;padding:0;background:#f8fafc;font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;padding:48px 16px;">
    <tr>
      <td align="center">
        <table width="560" cellpadding="0" cellspacing="0" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;max-width:560px;width:100%;box-shadow:0 4px 6px -1px rgba(0,0,0,0.05);">
          <!-- Header -->
          <tr>
            <td style="background:#f97316;padding:40px 40px 32px;text-align:center;">
              <div style="margin-bottom:16px;">
                <img src="{settings.FRONTEND_URL}/favicon.svg" alt="SoundInked" width="48" height="48" style="background:#ffffff;border-radius:12px;padding:8px;" />
              </div>
              <h1 style="margin:0;color:#ffffff;font-size:24px;font-weight:700;letter-spacing:-0.5px;">Welcome to SoundInked</h1>
              <p style="margin:8px 0 0;color:rgba(255,255,255,0.9);font-size:15px;">Your audio, transformed into intelligence</p>
            </td>
          </tr>
          <!-- Body -->
          <tr>
            <td style="padding:36px 40px;text-align:center;">
              <p style="margin:0 0 20px;color:#0f172a;font-size:16px;line-height:1.6;font-weight:500;">Hey {first_name} 👋</p>
              <p style="margin:0 0 20px;color:#475569;font-size:15px;line-height:1.7;">
                Your account is confirmed and ready to go. SoundInked turns your audio recordings into transcripts, summaries, and AI-powered insights — in minutes.
              </p>
              <!-- Feature pills -->
              <table width="100%" cellpadding="0" cellspacing="0" style="margin:28px 0;">
                <tr>
                  <td style="padding:4px;">
                    <table cellpadding="0" cellspacing="0" style="background:#fff7ed;border:1px solid #ffedd5;border-radius:10px;width:100%;">
                      <tr>
                        <td style="padding:14px 18px;color:#f97316;font-size:20px;width:44px;">✨</td>
                        <td style="padding:14px 18px 14px 0;text-align:left;">
                          <div style="color:#0f172a;font-size:14px;font-weight:600;margin-bottom:2px;">Accurate Transcription</div>
                          <div style="color:#64748b;font-size:13px;">Industry-leading accuracy with speaker detection</div>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
                <tr>
                  <td style="padding:4px;">
                    <table cellpadding="0" cellspacing="0" style="background:#f0fdfa;border:1px solid #ccfbf1;border-radius:10px;width:100%;">
                      <tr>
                        <td style="padding:14px 18px;color:#14b8a6;font-size:20px;width:44px;">🧠</td>
                        <td style="padding:14px 18px 14px 0;text-align:left;">
                          <div style="color:#0f172a;font-size:14px;font-weight:600;margin-bottom:2px;">AI Summaries & Insights</div>
                          <div style="color:#64748b;font-size:13px;">Key points, action items, and smart cards</div>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
                <tr>
                  <td style="padding:4px;">
                    <table cellpadding="0" cellspacing="0" style="background:#fefce8;border:1px solid #fef08a;border-radius:10px;width:100%;">
                      <tr>
                        <td style="padding:14px 18px;color:#eab308;font-size:20px;width:44px;">⚡</td>
                        <td style="padding:14px 18px 14px 0;text-align:left;">
                          <div style="color:#0f172a;font-size:14px;font-weight:600;margin-bottom:2px;">5 Free Credits Waiting</div>
                          <div style="color:#64748b;font-size:13px;">Start transcribing right now, no card needed</div>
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
                       style="display:inline-block;background:#f97316;color:#ffffff;font-size:15px;font-weight:600;text-decoration:none;padding:14px 36px;border-radius:8px;letter-spacing:0.2px;">
                      Start Transcribing →
                    </a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <!-- Footer -->
          <tr>
            <td style="background:#f1f5f9;padding:20px 40px;text-align:center;">
              <p style="margin:0;color:#64748b;font-size:13px;line-height:1.6;">
                You're receiving this because you created a SoundInked account.<br/>
                © 2026 SoundInked · <a href="{settings.FRONTEND_URL}/privacy" style="color:#f97316;text-decoration:none;">Privacy</a> · <a href="{settings.FRONTEND_URL}/terms" style="color:#f97316;text-decoration:none;">Terms</a>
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
                    "subject": "Welcome to SoundInked ✨",
                    "html": html,
                },
            )
            resp.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"[email] Failed to send welcome email to {to_email}: {e}")
        return False


async def send_bug_reply_email(to_email: str, reply_text: str) -> bool:
    """Send the operator's reply to a bug reporter via Resend."""
    safe = (reply_text or "").replace("<", "&lt;").replace(">", "&gt;")
    html = f"""
<!DOCTYPE html><html><body style="font-family:'Inter',Arial,sans-serif;color:#0f172a;">
<p>Hi,</p>
<p>Thanks for reporting an issue on SoundInked. Here's an update from our team:</p>
<blockquote style="border-left:3px solid #f97316;margin:16px 0;padding:8px 16px;color:#475569;">{safe}</blockquote>
<p style="color:#94a3b8;font-size:13px;">— The SoundInked team</p>
</body></html>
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
                    "subject": "Update on your SoundInked report",
                    "html": html,
                },
            )
            return resp.status_code in (200, 201)
    except Exception as e:
        logger.error(f"[email] Failed to send bug reply email to {to_email}: {e}")
        return False


async def send_subscription_ended_email(
    to_email: str,
    full_name: str,
    plan_label: str,
    reason: str = "cancelled",
) -> bool:
    """Tell a subscriber their paid plan has ended and the account is on Free.

    reason:
      "payment_failed" — renewal charge failed / past-due lapsed
      "cancelled"      — auto-renew was off; plan ran to period end
      "grandfathered"  — complimentary legacy pass expired
    """
    first_name = full_name.split()[0] if full_name else "there"
    if reason == "payment_failed":
        subject = f"Your SoundInked {plan_label} ended — payment didn't go through"
        heading = "We couldn't renew your plan"
        lead = (f"The renewal payment for your <strong>{plan_label}</strong> didn't go "
                f"through, so your account is now on the <strong>Free plan</strong>. "
                f"Any add-on credits you purchased are still yours and never expire.")
    elif reason == "grandfathered":
        subject = "Your complimentary SoundInked Pro access has ended"
        heading = "Your free Pro pass has ended"
        lead = ("Your complimentary <strong>Pro access</strong> has ended and your "
                "account is now on the <strong>Free plan</strong>. Any add-on credits "
                "you purchased are still yours and never expire.")
    else:  # cancelled
        subject = f"Your SoundInked {plan_label} has ended"
        heading = "Your plan has ended"
        lead = (f"Auto-renew was off, so your <strong>{plan_label}</strong> ran to the "
                f"end of its billing period and your account is now on the "
                f"<strong>Free plan</strong>. Any add-on credits you purchased are "
                f"still yours and never expire.")
    html = f"""
<!DOCTYPE html>
<html>
<head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /></head>
<body style="margin:0;padding:0;background:#f8fafc;font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;padding:48px 16px;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;max-width:560px;width:100%;">
        <tr><td style="background:#475569;padding:32px 40px;text-align:center;">
          <h1 style="margin:0;color:#ffffff;font-size:22px;font-weight:700;">{heading}</h1>
        </td></tr>
        <tr><td style="padding:32px 40px;">
          <p style="margin:0 0 16px;color:#0f172a;font-size:16px;font-weight:600;">Hey {first_name} 👋</p>
          <p style="margin:0 0 20px;color:#475569;font-size:15px;line-height:1.7;">{lead}</p>
          <p style="margin:0 0 20px;color:#475569;font-size:14px;">You can resubscribe anytime from your profile — your transcripts and settings are untouched.</p>
          <p style="margin:24px 0 0;color:#94a3b8;font-size:13px;">— The SoundInked team</p>
        </td></tr>
      </table>
    </td></tr>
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
                    "from": settings.RESEND_FROM,
                    "to": [to_email],
                    "subject": subject,
                    "html": html,
                },
            )
            return resp.status_code in (200, 201)
    except Exception as e:
        logger.error(f"[email] Failed to send subscription-ended email to {to_email}: {e}")
        return False


async def send_subscription_email(
    to_email: str,
    full_name: str,
    plan_label: str,
    credits,
    renews_at=None,
    renewed: bool = False,
) -> bool:
    """Confirm a subscription ACTIVATION or RENEWAL to the subscriber via Resend."""
    first_name = full_name.split()[0] if full_name else "there"
    try:
        credits_txt = f"{float(credits):,.0f}"
    except Exception:
        credits_txt = str(credits)
    # Format the renewal date without platform-specific strftime codes.
    renews_txt = ""
    if renews_at:
        try:
            from datetime import datetime
            dt = datetime.fromisoformat(str(renews_at).replace("Z", "+00:00"))
            renews_txt = f"{dt:%B} {dt.day}, {dt.year}"
        except Exception:
            renews_txt = str(renews_at)

    if renewed:
        subject = f"Your SoundInked {plan_label} renewed — credits refreshed"
        heading = "Your plan just renewed"
        lead = (f"Your <strong>{plan_label}</strong> renewed and your "
                f"<strong>{credits_txt}</strong> monthly credits have been "
                f"refreshed to full.")
    else:
        subject = f"You're on {plan_label} — subscription active ✨"
        heading = f"Welcome to {plan_label}"
        lead = (f"Your subscription is active and "
                f"<strong>{credits_txt}</strong> credits are in your account "
                f"now. Thanks for subscribing!")
    renew_line = (f"<p style=\"margin:0 0 20px;color:#475569;font-size:14px;\">"
                  f"Next renewal: <strong>{renews_txt}</strong>. Your monthly "
                  f"credits reset to full each renewal — you can cancel "
                  f"auto-renew anytime from your profile.</p>"
                  if renews_txt else "")
    html = f"""
<!DOCTYPE html>
<html>
<head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /></head>
<body style="margin:0;padding:0;background:#f8fafc;font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;padding:48px 16px;">
    <tr><td align="center">
      <table width="560" cellpadding="0" cellspacing="0" style="background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;max-width:560px;width:100%;">
        <tr><td style="background:#f97316;padding:32px 40px;text-align:center;">
          <h1 style="margin:0;color:#ffffff;font-size:22px;font-weight:700;">{heading}</h1>
        </td></tr>
        <tr><td style="padding:32px 40px;">
          <p style="margin:0 0 16px;color:#0f172a;font-size:16px;font-weight:600;">Hey {first_name} 👋</p>
          <p style="margin:0 0 20px;color:#475569;font-size:15px;line-height:1.7;">{lead}</p>
          {renew_line}
          <p style="margin:24px 0 0;color:#94a3b8;font-size:13px;">— The SoundInked team</p>
        </td></tr>
      </table>
    </td></tr>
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
                    "subject": subject,
                    "html": html,
                },
            )
            return resp.status_code in (200, 201)
    except Exception as e:
        logger.error(f"[email] Failed to send subscription email to {to_email}: {e}")
        return False
