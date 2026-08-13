


from fastapi import BackgroundTasks
from app.core.email_utils import send_email, build_html_email


def send_org_admin_creation_email(payload, org, temp_password, background_tasks: BackgroundTasks):
    subject = f"You are created as an Admin for {org.oname}"

    body = f"""
Dear {payload.name} Team,

You have been created as an Admin for the organization: {org.oname}.

Below are your login credentials to access your account:

----------------------------------------
Login Email: {payload.email}
Temporary Password: {temp_password}
----------------------------------------

Login Here:
https://xperiential.io/

For your security, please change your password after your first login.

If you have any questions or need support, feel free to contact us.

Best Regards,  
Super Admin Team  
Support Team
"""
    html_body = build_html_email(
        title=f"Admin Account Created - {org.oname}",
        subtitle=f"Hello {payload.name} Team, your admin account is ready.",
        sections=[
            ("Login Email", payload.email),
            ("Temporary Password", temp_password),
        ],
        cta_url="https://xperiential.io/",
        cta_text="Login Now"
    )
    background_tasks.add_task(send_email, payload.email, subject, body, html_body)


def send_org_admin_deleted_email(admin_email: str,admin_name: str,background_tasks: BackgroundTasks):
    subject = "You Have Been Removed From the Organization"

    body = f"""
Hello {admin_name},

You have been removed as an admin from your organization.

If you believe this was done by mistake, please contact your organization owner or support team immediately.

Regards,  
Support Team
"""
    html_body = build_html_email(
        title="Admin Access Removed",
        subtitle=f"Hello {admin_name}, your admin access has been removed.",
        sections=[
            ("Admin Email", admin_email),
            ("Status", "Removed"),
        ]
    )
    background_tasks.add_task(send_email, admin_email, subject, body, html_body)

def send_organization_creation_email(payload, temp_password, background_tasks: BackgroundTasks):
    subject = f"Your Organization Account Has Been Created  {payload.oname}"

    body = f"""
Dear {payload.oname} Team,

Your organization has been successfully registered on our platform by the Super Admin.

Below are your login credentials to access your account:

----------------------------------------
Login Email: {payload.email}
Temporary Password: {temp_password}
----------------------------------------

Login Here:
https://xperiential.io/

For your security, please change your password after your first login.

If you have any questions or need support, feel free to contact us.

Best Regards,  
Super Admin Team  
Support Team
"""
    html_body = build_html_email(
        title=f"Organization Account Created - {payload.oname}",
        subtitle="Your organization has been successfully registered.",
        sections=[
            ("Login Email", payload.email),
            ("Temporary Password", temp_password),
            ("Organization", payload.oname),
        ],
        cta_url="https://xperiential.io/",
        cta_text="Login Now"
    )
    background_tasks.add_task(send_email, payload.email, subject, body, html_body)



def send_organization_deleted_email(org_name: str, org_email: str, background_tasks: BackgroundTasks):
    subject = "Your Organization Account Has Been Deleted"

    body = f"""
Hello {org_name},

Your organization account has been deleted by the Super Admin.

If you believe this was a mistake, please contact support immediately.

Regards,  
Support Team
"""
    html_body = build_html_email(
        title="Organization Account Deleted",
        subtitle=f"Hello {org_name}, your organization account has been deleted.",
        sections=[
            ("Organization", org_name),
            ("Registered Email", org_email),
        ]
    )
    background_tasks.add_task(send_email, org_email, subject, body, html_body)


def send_verification_email(email: str, token: str, background_tasks: BackgroundTasks):
    verify_link = f"https://api.xperiential.io/super/verify-email?token={token}"
    # verify_link = f"https://b2b0-182-70-240-84.ngrok-free.app/super/verify-email?token={token}"

    subject = "Verify Your Email - Organization Account"

    body = f"""
Dear User,

You have been invited to access the platform.

Before you can log in, please verify your email address by clicking the link below:

----------------------------------------
Verification Link:
{verify_link}
----------------------------------------

This link will expire in 24 hours.

If you did not expect this invitation, you can safely ignore this email.

Best Regards,  
Support Team
"""

    html_body = build_html_email(
        title="Verify Your Email",
        subtitle="Please verify your email to activate your account.",
        sections=[
            ("Email", email),
            ("Action", "Email Verification Required"),
        ],
        cta_url=verify_link,
        cta_text="Verify Email"
    )

    background_tasks.add_task(send_email, email, subject, body, html_body)


def send_admin_verification_email(email: str, token: str, background_tasks: BackgroundTasks):
    # verify_link = f"https://b2b0-182-70-240-84.ngrok-free.app/org/admin/verify-email?token={token}"
    verify_link = f"https://api.xperiential.io/org/admin/verify-email?token={token}"
    subject = "Verify Your Email - Admin Account"

    body = f"""
Dear Admin,

You have been invited to join the platform as an administrator.

Before you can access your dashboard, please verify your email address by clicking the link below:

----------------------------------------
Verification Link:
{verify_link}
----------------------------------------

Once verified, you will be able to set your password and log in.

If you did not expect this invitation, you can safely ignore this email.

Best Regards,  
Support Team
"""

    html_body = build_html_email(
        title="Verify Your Admin Account",
        subtitle="Please verify your email to activate your admin access.",
        sections=[
            ("Email", email),
            ("Role", "Administrator"),
            ("Action", "Email Verification Required"),
        ],
        cta_url=verify_link,
        cta_text="Verify Email"
    )

    background_tasks.add_task(send_email, email, subject, body, html_body)