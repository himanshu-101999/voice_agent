import secrets
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from html import escape
import aiosmtplib
from app.core.config import settings


def build_html_email(
    title: str,
    subtitle: str | None = None,
    sections: list[tuple[str, str]] | None = None,
    cta_url: str | None = None,
    cta_text: str = "Open Dashboard"
) -> str:
    section_html = ""
    for label, value in (sections or []):
        safe_label = escape(str(label or ""))
        safe_value = escape(str(value or "N/A")).replace("\n", "<br/>")
        section_html += f"""
        <tr>
          <td style="padding:10px 0;border-bottom:1px solid #eef2f7;">
            <div style="font-size:12px;color:#6b7280;">{safe_label}</div>
            <div style="font-size:14px;color:#111827;font-weight:600;line-height:1.4;">{safe_value}</div>
          </td>
        </tr>
        """

    subtitle_html = ""
    if subtitle:
        subtitle_html = f'<p style="margin:0 0 18px 0;color:#4b5563;font-size:14px;line-height:1.5;">{escape(subtitle)}</p>'

    cta_html = ""
    if cta_url:
        cta_html = f"""
        <div style="margin-top:20px;">
          <a href="{escape(cta_url)}" style="display:inline-block;background:#2563eb;color:#ffffff;text-decoration:none;padding:10px 16px;border-radius:8px;font-size:14px;font-weight:600;">
            {escape(cta_text)}
          </a>
        </div>
        """

    return f"""
<!doctype html>
<html>
  <body style="margin:0;background:#f3f6fb;padding:24px;font-family:Arial,sans-serif;color:#111827;">
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
      <tr>
        <td align="center">
          <table role="presentation" width="620" cellspacing="0" cellpadding="0" style="max-width:620px;background:#ffffff;border:1px solid #e5e7eb;border-radius:12px;overflow:hidden;">
            <tr>
              <td style="background:#1d4ed8;padding:18px 24px;color:#ffffff;">
                <h2 style="margin:0;font-size:20px;font-weight:700;">{escape(title)}</h2>
              </td>
            </tr>
            <tr>
              <td style="padding:22px 24px 18px 24px;">
                {subtitle_html}
                <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
                  {section_html}
                </table>
                {cta_html}
              </td>
            </tr>
            <tr>
              <td style="padding:14px 24px 20px 24px;color:#6b7280;font-size:12px;border-top:1px solid #eef2f7;">
                Regards,<br/>Support System
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
  </body>
</html>
"""


async def send_email(to_email: str, subject: str, body: str, html_body: str | None = None):
    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = settings.FROM_EMAIL
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))
        if html_body:
            msg.attach(MIMEText(html_body, "html"))

        await aiosmtplib.send(
            msg,
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            username=settings.SMTP_USER,
            password=settings.SMTP_PASS,
            start_tls=True,
        )

        print(f" Email sent successfully to {to_email}")

    except Exception as e:
        print(f" Error sending email: {e}")
        raise e 


def generate_random_password(length: int = 7) -> str:
    """
    Generate a secure random password.
    """
    return secrets.token_urlsafe(length)[:length]


import smtplib
from email.mime.text import MIMEText


def send_chatbot_email(to_email: str, chatbot_link: str, name: str):

    html_content = f"""
    <html>
    <body style="font-family: Arial; background:#f4f6f8; padding:20px;">
        
        <div style="max-width:600px;margin:auto;background:white;border-radius:8px;overflow:hidden;">
            
            <div style="background:#2f55d4;color:white;padding:15px;font-size:18px;">
                Chatbot Access Granted
            </div>

            <div style="padding:20px;">
                <p>Hello {name},</p>

                <p>You have been granted access to a chatbot.</p>

                <p><strong>Email:</strong> {to_email}</p>
                <p><strong>Role:</strong> AI Agent User</p>

                <div style="text-align:center;margin-top:30px;">
                    <a href="{chatbot_link}" 
                       style="background:#2f55d4;color:white;padding:12px 20px;text-decoration:none;border-radius:6px;">
                       Open Chatbot
                    </a>
                </div>

                <p style="margin-top:20px;font-size:12px;color:gray;">
                    If button doesn't work:<br>
                    {chatbot_link}
                </p>
            </div>

        </div>

    </body>
    </html>
    """

    msg = MIMEText(html_content, "html")
    msg["Subject"] = "Chatbot Access"
    msg["From"] = "your_email@gmail.com"
    msg["To"] = to_email

    with smtplib.SMTP("smtp.gmail.com", 587) as server:
        server.starttls()
        server.login("your_email@gmail.com", "your_app_password")  
        server.send_message(msg)