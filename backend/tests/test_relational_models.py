
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import (
    Base,
    Workspace,
    Project,
    Task,
    TaskStatus,
    TaskList,
    User,
)


def test_project_deletion_cascades_to_tasks_and_task_lists():
    engine = create_engine("sqlite:///:memory:")

    Base.metadata.create_all(bind=engine)

    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as db:
        workspace = Workspace(
            name="Test Workspace",
            slug="test-workspace"
        )

        project = Project(
            name="Test Project",
            client_name="Test Client",
            description="Testing cascade deletion",
            workspace=workspace
        )

        task_list = TaskList(
            name="Development",
            project=project
        )

        user = User(
            name="Test User",
            email="test@example.com"
        )

        task = Task(
            title="Test Task",
            status=TaskStatus.TODO,
            project=project,
            task_list=task_list,
            assignee=user
        )

        db.add(project)
        db.add(user)
        db.commit()

        project_id = project.id

        # Verify the relationships before deletion.
        assert len(project.tasks) == 1
        assert len(project.task_lists) == 1
        assert task.assignee.email == "test@example.com"

        # Delete the project.
        db.delete(project)
        db.commit()

        # Verify child records were deleted.
        assert db.query(Project).filter_by(id=project_id).count() == 0
        assert db.query(Task).count() == 0
        assert db.query(TaskList).count() == 0

    Base.metadata.drop_all(bind=engine)
    engine.dispose()
