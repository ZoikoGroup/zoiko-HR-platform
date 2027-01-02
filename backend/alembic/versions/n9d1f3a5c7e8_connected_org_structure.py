"""One connected organisation structure: teams, and links from names to department / position records.

* `teams` (new table) and `employees.team_id`; each organisation's list starts from the team names already on its employees.
* `department_id` on positions, assets, courses and training programs; `designation_id` on requisitions, candidates, offers
  and new hires. Names already stored are linked when exactly one record of the same organisation has that name. Every
  other name is left as it is and shown to HR under Organization Chart, "Names to match".
* `recruitment_requisitions.employment_type_key`: the organisation's own employment type (offers, hires and employees have it).
* department codes become unique inside an organisation (they were unique across all of them).

Nothing is deleted, and no name changes except for spacing and capitals of a linked department or team. Re-runnable: what already exists is skipped.

Revision ID: n9d1f3a5c7e8
Revises: m8c0e2a4b6d7
"""
import sqlalchemy as sa
from alembic import op

revision = "n9d1f3a5c7e8"
down_revision = "m8c0e2a4b6d7"
branch_labels = None
depends_on = None

# (table, id column, parent, name column, parent's name column)
LINKS = [
    ("designations", "department_id", "departments", "department_name", "name"),
    ("assets", "department_id", "departments", "department", "name"),
    ("learning_courses", "department_id", "departments", "department", "name"),
    ("learning_training_programs", "department_id", "departments", "department", "name"),
    ("recruitment_requisitions", "designation_id", "designations", "title", "title"),
    ("recruitment_candidates", "designation_id", "designations", "position", "title"),
    ("recruitment_offers", "designation_id", "designations", "position", "title"),
    ("onboarding_new_hires", "designation_id", "designations", "position", "title"),
]
CODES = [("code", "uq_departments_org_code"), ("department_code", "uq_departments_org_department_code")]


def _columns(table: str) -> set:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _key(name) -> str:
    return " ".join(str(name or "").split()).casefold()


def _pairs() -> list:
    out = [{"child": t, "column": c, "parent": p, "ondelete": None} for t, c, p, _n, _pn in LINKS]
    return out + [{"child": "employees", "column": "team_id", "parent": "teams", "ondelete": "SET NULL"},
                  {"child": "teams", "column": "department_id", "parent": "departments", "ondelete": None},
                  {"child": "teams", "column": "lead_employee_id", "parent": "employees", "ondelete": "SET NULL"}]


def _single_column_uniques(bind) -> list:
    """(constraint or index name, column, is a constraint) of the old platform-wide unique codes, whatever they are called."""
    insp = sa.inspect(bind)
    found = [(u["name"], u["column_names"][0], True) for u in insp.get_unique_constraints("departments")
             if u["column_names"] in (["code"], ["department_code"])]
    names = {f[0] for f in found}
    return found + [(i["name"], i["column_names"][0], False) for i in insp.get_indexes("departments")
                    if i.get("unique") and i["column_names"] in (["code"], ["department_code"]) and i["name"] not in names]


def upgrade() -> None:
    bind = op.get_bind()
    if "teams" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "teams",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("department_id", sa.Integer(), nullable=True),
            sa.Column("lead_employee_id", sa.Integer(), nullable=True),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"]),
            sa.ForeignKeyConstraint(["department_id"], ["departments.id"]),
            sa.ForeignKeyConstraint(["lead_employee_id"], ["employees.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("id", "organization_id", "department_id"):
            op.create_index(f"ix_teams_{column}", "teams", [column])
    for table, column, parent, _name, _parent_name in LINKS + [("employees", "team_id", "teams", None, None)]:
        if column in _columns(table):
            continue
        with op.batch_alter_table(table) as batch:
            batch.add_column(sa.Column(column, sa.Integer(), nullable=True))
            batch.create_foreign_key(f"fk_{table}_{column}", parent, [column], ["id"],
                                     ondelete="SET NULL" if parent == "teams" else None)
        op.create_index(f"ix_{table}_{column}", table, [column])

    if "employment_type_key" not in _columns("recruitment_requisitions"):
        op.add_column("recruitment_requisitions", sa.Column("employment_type_key", sa.String(length=64), nullable=True))

    # codes: inside an organisation instead of across all of them
    old = _single_column_uniques(bind)
    have = {u["name"] for u in sa.inspect(bind).get_unique_constraints("departments")}
    for name, _column, is_constraint in old:
        if not name:                                       # SQLite's unnamed column constraint: only test databases have it
            continue
        if is_constraint:
            with op.batch_alter_table("departments") as batch:
                batch.drop_constraint(name, type_="unique")
        else:
            op.drop_index(name, table_name="departments")
    for column, name in CODES:
        if name not in have:
            with op.batch_alter_table("departments") as batch:
                batch.create_unique_constraint(name, ["organization_id", column])

    if bind.dialect.name == "postgresql":
        from app.core.privacy import rls
        for stmt in rls.enable_sql([{"table": "teams", "using": f"({rls.TENANT_EXPR}) OR {rls.SYSTEM_EXPR}"}]):
            op.execute(stmt)
        major = int(bind.exec_driver_sql("SHOW server_version_num").scalar()) // 10000
        for stmt in rls.composite_fk_sql(_pairs(), pg_major=major):
            op.execute(stmt)
    _start_teams(bind)
    for link in LINKS:
        _link_names(bind, *link)


def _start_teams(bind) -> None:
    """One team per team name already typed on an organisation's employees. It belongs to a department when everybody in
    it is in the same one."""
    rows = bind.execute(sa.text("SELECT id, organization_id, team, department_id FROM employees "
                                "WHERE team IS NOT NULL AND team_id IS NULL AND organization_id IS NOT NULL ORDER BY id")).fetchall()
    have = {(o, _key(n)): i for i, o, n in bind.execute(sa.text("SELECT id, organization_id, name FROM teams ORDER BY id DESC")).fetchall()}
    groups: dict = {}
    for emp_id, org_id, name, department_id in rows:
        if _key(name) not in ("", "none"):                 # "None": a blank cell of an older Excel import
            groups.setdefault((org_id, _key(name)), []).append((emp_id, " ".join(name.split()), department_id))
    for group, people in groups.items():
        if group not in have:
            departments = {d for _e, _n, d in people}
            bind.execute(sa.text("INSERT INTO teams (organization_id, name, department_id, is_active, created_at, updated_at) "
                                 "VALUES (:o, :n, :d, :yes, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"),
                         {"o": group[0], "n": people[0][1], "d": departments.pop() if len(departments) == 1 else None, "yes": True})
            have[group] = bind.execute(sa.text("SELECT MAX(id) FROM teams WHERE organization_id = :o AND name = :n"),
                                       {"o": group[0], "n": people[0][1]}).scalar()
        bind.execute(sa.text("UPDATE employees SET team_id = :t, team = (SELECT name FROM teams WHERE id = :t) WHERE id = :e"),
                     [{"t": have[group], "e": emp_id} for emp_id, _name, _department in people])


def _link_names(bind, table, column, parent, name_column, parent_name) -> None:
    active = "is_active" if parent == "departments" else "(COALESCE(status, 'active') = 'active')"
    found: dict = {}
    for row_id, org_id, name, used in bind.execute(sa.text(
            f"SELECT id, organization_id, {parent_name}, {active} FROM {parent}")).fetchall():
        if _key(name):
            found.setdefault((org_id, _key(name)), []).append((row_id, bool(used)))
    for row_id, org_id, name in bind.execute(sa.text(
            f"SELECT id, organization_id, {name_column} FROM {table} WHERE {column} IS NULL AND {name_column} IS NOT NULL")).fetchall():
        matches = found.get((org_id, _key(name))) or []
        if len(matches) > 1:
            matches = [m for m in matches if m[1]]
        if len(matches) == 1:
            # a department's name takes the record's own spelling ("design " -> "Design"), so filters find it; the
            # position on a requisition, offer or hire keeps the words it was written with
            same = f", {name_column} = (SELECT {parent_name} FROM {parent} WHERE id = :p)" if parent == "departments" else ""
            bind.execute(sa.text(f"UPDATE {table} SET {column} = :p{same} WHERE id = :i"), {"p": matches[0][0], "i": row_id})


def downgrade() -> None:
    """The names stay on every row; only the links and the teams list go. Platform-wide unique codes come back only if no two
    organisations use the same code by then."""
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        from app.core.privacy import rls
        for p in _pairs():                                 # not composite_fk_drop_sql: it also drops keys other tables use
            name = rls._short(f"fk_{p['child']}_{p['column']}_tenant")
            op.execute(f'ALTER TABLE "{p["child"]}" DROP CONSTRAINT IF EXISTS "{name}"')
    for table, column, _parent, _name, _parent_name in LINKS + [("employees", "team_id", "teams", None, None)]:
        if column in _columns(table):
            op.drop_index(f"ix_{table}_{column}", table_name=table)
            with op.batch_alter_table(table) as batch:
                batch.drop_column(column)
    if "employment_type_key" in _columns("recruitment_requisitions"):
        with op.batch_alter_table("recruitment_requisitions") as batch:
            batch.drop_column("employment_type_key")
    if "teams" in sa.inspect(bind).get_table_names():
        op.drop_table("teams")
    for column, name in CODES:
        with op.batch_alter_table("departments") as batch:
            batch.drop_constraint(name, type_="unique")
        shared = bind.execute(sa.text(f"SELECT COUNT(*) FROM (SELECT {column} FROM departments WHERE {column} IS NOT NULL "
                                      f"GROUP BY {column} HAVING COUNT(*) > 1) s")).scalar()
        if not shared:
            with op.batch_alter_table("departments") as batch:
                batch.create_unique_constraint(f"departments_{column}_key", [column])
