from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    Workspace,
    Project,
    Task,
    TaskStatus,
    AuditLog,
)

from app.services.report_generator import (
    generate_sprint_csv,
    generate_sprint_pdf,
)


OUTPUT_DIRECTORY = (
    Path(__file__).resolve().parents[1]
    / "sample_reports"
)


def generate_samples():
    engine = create_engine("sqlite:///:memory:")

    Base.metadata.create_all(engine)

    TestSession = sessionmaker(
        bind=engine,
        autocommit=False,
        autoflush=False,
    )

    now = datetime.now(timezone.utc)

    try:
        with TestSession() as db:

            workspace = Workspace(
                id="demo-workspace",
                name="SprintPulse Demo Workspace",
                slug="sprintpulse-demo",
            )

            db.add(workspace)
            db.flush()

            project = Project(
                id="demo-project",
                name="SprintPulse Demo Project",
                description="Synthetic sprint report demonstration",
                client_name="Demo Client",
                workspace_id=workspace.id,
            )

            db.add(project)
            db.flush()

            task_definitions = [
                {
                    "title": "Implement JWT Authentication",
                    "status": TaskStatus.DONE,
                    "priority": "HIGH",
                    "created_days": 12,
                    "completed_days": 8,
                    "due_days": -7,
                },
                {
                    "title": "Build Project Dashboard",
                    "status": TaskStatus.DONE,
                    "priority": "HIGH",
                    "created_days": 10,
                    "completed_days": 5,
                    "due_days": -4,
                },
                {
                    "title": "Implement PostgreSQL Search",
                    "status": TaskStatus.DONE,
                    "priority": "MEDIUM",
                    "created_days": 8,
                    "completed_days": 3,
                    "due_days": -2,
                },
                {
                    "title": "Configure Background Workers",
                    "status": TaskStatus.DONE,
                    "priority": "HIGH",
                    "created_days": 6,
                    "completed_days": 2,
                    "due_days": -1,
                },
                {
                    "title": "Integrate Object Storage",
                    "status": TaskStatus.DONE,
                    "priority": "MEDIUM",
                    "created_days": 5,
                    "completed_days": 1,
                    "due_days": 1,
                },
                {
                    "title": "Optimize Database Queries",
                    "status": TaskStatus.IN_PROGRESS,
                    "priority": "HIGH",
                    "created_days": 7,
                    "completed_days": None,
                    "due_days": -2,
                },
                {
                    "title": "Build Notification Settings",
                    "status": TaskStatus.IN_PROGRESS,
                    "priority": "MEDIUM",
                    "created_days": 4,
                    "completed_days": None,
                    "due_days": 3,
                },
                {
                    "title": "Update API Documentation",
                    "status": TaskStatus.TODO,
                    "priority": "LOW",
                    "created_days": 3,
                    "completed_days": None,
                    "due_days": -1,
                },
                {
                    "title": "Implement Dashboard Analytics",
                    "status": TaskStatus.TODO,
                    "priority": "MEDIUM",
                    "created_days": 2,
                    "completed_days": None,
                    "due_days": 5,
                },
                {
                    "title": "Prepare Production Deployment",
                    "status": TaskStatus.TODO,
                    "priority": "HIGH",
                    "created_days": 1,
                    "completed_days": None,
                    "due_days": 7,
                },
            ]

            for index, definition in enumerate(
                task_definitions,
                start=1,
            ):
                created_at = now - timedelta(
                    days=definition["created_days"]
                )

                task = Task(
                    id=f"demo-task-{index:03d}",
                    title=definition["title"],
                    status=definition["status"],
                    priority=definition["priority"],
                    project_id=project.id,
                    created_at=created_at,
                    due_date=(
                        now + timedelta(
                            days=definition["due_days"]
                        )
                    ).date(),
                )

                db.add(task)
                db.flush()

                db.add(
                    AuditLog(
                        action="TASK_CREATED",
                        entity_type="TASK",
                        entity_id=task.id,
                        entity_name=task.title,
                        project_id=project.id,
                        actor_name="Demo User",
                        old_value=None,
                        new_value={"status": "TODO"},
                        timestamp=created_at,
                    )
                )

                if definition["completed_days"] is not None:
                    completed_at = now - timedelta(
                        days=definition["completed_days"]
                    )

                    db.add(
                        AuditLog(
                            action="TASK_MOVED",
                            entity_type="TASK",
                            entity_id=task.id,
                            entity_name=task.title,
                            project_id=project.id,
                            actor_name="Demo User",
                            old_value={"status": "IN_PROGRESS"},
                            new_value={"status": "DONE"},
                            timestamp=completed_at,
                        )
                    )

            db.commit()

            OUTPUT_DIRECTORY.mkdir(
                parents=True,
                exist_ok=True,
            )

            csv_content = generate_sprint_csv(
                project.id,
                db=db,
            )

            pdf_content = generate_sprint_pdf(
                project.id,
                db=db,
            )

            csv_path = (
                OUTPUT_DIRECTORY
                / "sample-sprint-report.csv"
            )

            pdf_path = (
                OUTPUT_DIRECTORY
                / "sample-sprint-report.pdf"
            )

            csv_path.write_bytes(csv_content)
            pdf_path.write_bytes(pdf_content)

            print("Sample reports generated successfully.")
            print()
            print(f"CSV: {csv_path}")
            print(f"CSV size: {len(csv_content)} bytes")
            print()
            print(f"PDF: {pdf_path}")
            print(f"PDF size: {len(pdf_content)} bytes")

    finally:
        engine.dispose()


if __name__ == "__main__":
    generate_samples()