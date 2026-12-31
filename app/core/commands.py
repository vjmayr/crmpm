import click

from app.core.models import User
from app.extensions import db


@click.command("create-user")
@click.option("--email", prompt=True)
@click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
def create_user_command(email, password):
    """Create the login, or reset its password if the email already exists."""
    email = email.strip().lower()
    user = User.query.filter_by(email=email).first()
    action = "Reset"
    if user is None:
        user = User(email=email)
        db.session.add(user)
        action = "Created"
    user.set_password(password)
    db.session.commit()
    click.echo(f"{action} login {email}")


def register_commands(app):
    app.cli.add_command(create_user_command)
