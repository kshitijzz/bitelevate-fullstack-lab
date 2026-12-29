
import logging
import os
import smtplib
import ssl

from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from urllib.parse import urlencode

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core import config
from app.models import Task, User


logger = logging.getLogger(__name__)


TEMPLATE_DIR = (
    Path(__file__).resolve().parents[1]
    / "templates"
    / "emails"
)


template_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


PRIORITY_STYLES = {
    "HIGH": {
        "background": "#fee2e2",
        "color": "#991b1b",
    },
    "MEDIUM": {
        "background": "#fef3c7",
        "color": "#92400e",
    },
    "LOW": {
        "background": "#dcfce7",
        "color": "#166534",
    },
}


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(
        name,
        str(default),
    ).strip().lower() in {"true", "1", "yes"}


def build_task_url(task: Task) -> str:
    """Build a direct frontend link to the assigned task."""

    frontend_url = os.getenv(
        "FRONTEND_URL",
        "http://localhost:3000",
    ).rstrip("/")

    query = urlencode({
        "project_id": task.project_id,
        "task_id": task.id,
    })

    return f"{frontend_url}/dashboard?{query}"


def render_task_assignment_email(
    task: Task,
    assignee: User,
    assigner: User,
) -> str:
    """Render the task assignment HTML template."""

    priority = str(task.priority or "MEDIUM").upper()

    if priority not in PRIORITY_STYLES:
        priority = "MEDIUM"

    styles = PRIORITY_STYLES[priority]

    template = template_env.get_template(
        "task_assignment.html"
    )

    return template.render(
        task_title=task.title,
        assignee_name=assignee.name,
        assigner_name=assigner.name,
        priority=priority,
        priority_bg=styles["background"],
        priority_color=styles["color"],
        task_url=build_task_url(task),
    )


def send_task_assignment_email(
    task: Task,
    assignee: User,
    assigner: User,
) -> bool:
    """Send an assignment notification through SMTP."""

    if not env_bool("EMAIL_ENABLED"):
        logger.info("Email notifications are disabled")
        return False

    smtp_host = os.getenv("SMTP_HOST", "localhost")
    smtp_port = int(os.getenv("SMTP_PORT", "1025"))
    smtp_username = os.getenv("SMTP_USERNAME", "")
    smtp_password = os.getenv("SMTP_PASSWORD", "")
    smtp_timeout = float(os.getenv("SMTP_TIMEOUT", "10"))

    use_tls = env_bool("SMTP_USE_TLS")
    use_ssl = env_bool("SMTP_USE_SSL")

    if use_tls and use_ssl:
        raise ValueError(
            "SMTP_USE_TLS and SMTP_USE_SSL cannot both be enabled"
        )

    sender_email = os.getenv(
        "SMTP_FROM_EMAIL",
        "notifications@sprintpulse.local",
    )

    sender_name = os.getenv(
        "SMTP_FROM_NAME",
        "SprintPulse",
    )

    # Prevent newline characters in email headers.
    safe_title = " ".join(task.title.split())

    message = EmailMessage()

    message["Subject"] = f"Task assigned: {safe_title}"
    message["From"] = formataddr(
        (sender_name, sender_email)
    )
    message["To"] = assignee.email

    # Plain-text fallback for email clients without HTML support.
    message.set_content(
        f"Hi {assignee.name},\n\n"
        f"{assigner.name} has assigned a task to you.\n\n"
        f"Task: {task.title}\n"
        f"Priority: {task.priority}\n\n"
        f"View task: {build_task_url(task)}\n\n"
        "SprintPulse"
    )

    message.add_alternative(
        render_task_assignment_email(
            task,
            assignee,
            assigner,
        ),
        subtype="html",
    )

    context = ssl.create_default_context()

    if use_ssl:
        connection = smtplib.SMTP_SSL(
            smtp_host,
            smtp_port,
            timeout=smtp_timeout,
            context=context,
        )
    else:
        connection = smtplib.SMTP(
            smtp_host,
            smtp_port,
            timeout=smtp_timeout,
        )

    with connection as smtp:
        if use_tls:
            smtp.starttls(context=context)

        if smtp_username:
            smtp.login(
                smtp_username,
                smtp_password,
            )

        smtp.send_message(message)

    logger.info(
        "Task assignment email sent: task_id=%s assignee_id=%s",
        task.id,
        assignee.id,
    )

    return True
