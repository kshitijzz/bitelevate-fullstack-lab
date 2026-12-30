
import logging
import os
import smtplib
import ssl

from datetime import date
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

def send_email_message(message: EmailMessage) -> None:
    """Send an email using the configured SMTP server."""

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


def send_task_assignment_email(
    task: Task,
    assignee: User,
    assigner: User,
) -> bool:
    """Send an assignment notification through SMTP."""

    if not env_bool("EMAIL_ENABLED"):
        logger.info("Email notifications are disabled")
        return False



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

    send_email_message(message)

    logger.info(
        "Task assignment email sent: task_id=%s assignee_id=%s",
        task.id,
        assignee.id,
    )

    return True

def send_overdue_digest_email(
    user: User,
    tasks: list[Task],
    today: date,
) -> bool:
    """Send a summary of approaching and overdue deadlines."""

    if not env_bool("EMAIL_ENABLED"):
        return False

    if not tasks:
        return False

    task_items = []

    for task in tasks:

        if task.due_date < today:
            deadline_status = "Overdue"

        elif task.due_date == today:
            deadline_status = "Due today"

        else:
            deadline_status = "Due tomorrow"

        task_items.append({
            "title": task.title,
            "priority": task.priority,
            "due_date": task.due_date.isoformat(),
            "deadline_status": deadline_status,
            "url": build_task_url(task),
        })

    sender_email = os.getenv(
        "SMTP_FROM_EMAIL",
        "notifications@sprintpulse.local",
    )

    sender_name = os.getenv(
        "SMTP_FROM_NAME",
        "SprintPulse",
    )

    message = EmailMessage()

    task_count = len(task_items)
    task_label = "task" if task_count == 1 else "tasks"

    message["Subject"] = (
        f"SprintPulse: Daily task reminder ({task_count} {task_label})"
    )

    message["From"] = formataddr(
        (sender_name, sender_email)
    )

    message["To"] = user.email

    plain_text = [
        f"Hi {user.name},",
        "",
        "Here are your approaching and overdue deadlines:",
        "",
    ]

    for item in task_items:
        plain_text.append(
            f"{item['title']} - "
            f"{item['deadline_status']} "
            f"({item['due_date']})"
        )

        plain_text.append(item["url"])
        plain_text.append("")

    plain_text.append("SprintPulse")

    message.set_content("\n".join(plain_text))

    template = template_env.get_template(
        "overdue_digest.html"
    )

    html = template.render(
    user_name=user.name,
    tasks=task_items,
    task_count=task_count,
    today=today.isoformat(),
    )

    message.add_alternative(
        html,
        subtype="html",
    )

    send_email_message(message)

    logger.info(
        "Overdue digest sent: user_id=%s task_count=%s",
        user.id,
        len(tasks),
    )

    return True