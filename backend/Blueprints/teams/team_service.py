from datetime import datetime

from Blueprints.auth.authentication import EMAIL_PATTERN, MAX_EMAIL_LENGTH, normalize_email
from Blueprints.billing.team_time import find_owned_team, is_active, lock_team, occupied_seats
from Blueprints.services.access.access_service import utc_now
from extensions import db
from models import Team, TeamMember, Usuario


class TeamError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def invite_people(owner: Usuario, emails_text: str, now: datetime | None = None) -> list[TeamMember]:
    now = now or utc_now()
    emails = parse_emails(emails_text)
    team = lock_team(owner.id)

    if not is_active(team, now):
        raise TeamError("Renove o PRO Equipe para convidar pessoas.")

    already_in_team = {owner.email, *(member.email for member in team.members)}
    new_emails = [email for email in emails if email not in already_in_team]

    if not new_emails:
        raise TeamError("Essas pessoas já estão na sua equipe.")

    free_seats = team.seats - occupied_seats(team)

    if len(new_emails) > free_seats:
        raise TeamError(
            f"Você tem {free_seats} vagas livres e informou {len(new_emails)} e-mails. "
            "Compre vagas extras ou remova alguém."
        )

    members = [TeamMember(team_id=team.id, email=email, invited_at=now) for email in new_emails]
    db.session.add_all(members)
    db.session.commit()

    return members


def parse_emails(text: str) -> list[str]:
    parts = text.replace(",", " ").replace(";", " ").split()
    emails = list(dict.fromkeys(normalize_email(part) for part in parts))

    if not emails:
        raise TeamError("Informe pelo menos um e-mail.")

    for email in emails:
        if len(email) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.fullmatch(email):
            raise TeamError(f"Este e-mail não parece certo: {email[:80]}")

    return emails


def find_team_member(owner: Usuario, member_id: str) -> TeamMember | None:
    team = find_owned_team(owner)

    if team is None:
        return None

    return TeamMember.query.filter_by(id=member_id, team_id=team.id).first()


def remove_member(member: TeamMember) -> None:
    db.session.delete(member)
    db.session.commit()


def leave_team(user: Usuario) -> None:
    TeamMember.query.filter_by(user_id=user.id).delete()
    db.session.commit()


def find_invitation(invite_id: str) -> TeamMember | None:
    return db.session.get(TeamMember, invite_id)


def accept_invitation(user: Usuario, invite_id: str, now: datetime | None = None) -> Team:
    now = now or utc_now()
    member = find_invitation(invite_id)

    if member is None:
        raise TeamError("Este convite não vale mais. Peça outro a quem convidou você.")

    if member.email != user.email:
        raise TeamError("Este convite é de outro e-mail. Entre com a conta que foi convidada.")

    if not is_active(member.team, now):
        raise TeamError("O PRO Equipe deste convite venceu. Avise quem convidou você.")

    leave_expired_team(user, member, now)
    member.user_id = user.id
    member.accepted_at = member.accepted_at or now
    db.session.commit()

    return member.team


def leave_expired_team(user: Usuario, invitation: TeamMember, now: datetime) -> None:
    current = TeamMember.query.filter_by(user_id=user.id).first()

    if current is None or current.id == invitation.id:
        return

    if is_active(current.team, now):
        raise TeamError("Você já está em outra equipe. Saia dela para aceitar este convite.")

    db.session.delete(current)
    db.session.flush()
