"""
modules/hr/learning_router.py
------------------------------
Defines all HTTP endpoints for the Learning & Development sub-module.
"""

from datetime import date
from typing import Optional

from app.core.pagination import Page
from fastapi import APIRouter, Depends, Query, status, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.dependencies import get_current_user, get_current_admin

from app.modules.hr import learning_service
from app.modules.employee import ownership
from app.core.exceptions import NotFoundException
from app.modules.hr.schemas import CourseAssign
from app.modules.hr.schemas import (
    SuccessResponse,
    CourseCreate, CourseUpdate, CourseResponse,
    EnrollmentCreate, EnrollmentUpdate, EnrollmentResponse,
    LearningPathCreate, LearningPathUpdate, LearningPathItemCreate,
    LearningPathItemResponse, LearningPathResponse,
    CertificationCreate, CertificationUpdate, CertificationResponse,
    SkillCreate, SkillUpdate, SkillResponse,
    AssessmentCreate, AssessmentUpdate, AssessmentResponse,
    QuestionCreate, QuestionUpdate, QuestionResponse,
    QuizAttemptStart, QuizAttemptSubmit, QuizAttemptGrade, QuizAttemptResponse,
    TrainingProgramCreate, TrainingProgramUpdate, TrainingProgramResponse,
    ProgramAssignmentCreate, ProgramAssignmentUpdate, ProgramAssignmentResponse,
    CalendarEventCreate, CalendarEventUpdate, CalendarEventResponse,
    LearningDashboardResponse,
)

learning_router = APIRouter(prefix="/hr/learning", tags=["Learning"])


# ════════════════════════════════════════════════════════════════════════════
# DASHBOARD
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/dashboard",
    response_model=LearningDashboardResponse,
    summary="Learning dashboard overview",
    description="Returns aggregated learning metrics: course counts, enrollments, completion rate, etc."
)
def learning_dashboard(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.get_learning_dashboard(db, organization_id=current_user.organization_id)


# ════════════════════════════════════════════════════════════════════════════
# COURSES
# ════════════════════════════════════════════════════════════════════════════

def _is_learner(user) -> bool:
    role = getattr(getattr(user, "role", None), "value", getattr(user, "role", None))
    return str(role) not in ("admin", "hr_admin", "super_admin")


# Whose learning records a caller sees (enrollments, certifications, skills, quiz attempts, program participants):
# the organization admin and HR admin see everyone's; a manager sees their own and their direct reports'; anyone else sees
# only their own. A record outside that answers 404. Organization-wide reports, their exports and the dashboard are admin only.

def _visible_or_404(db, user, employee_id, resource: str, record_id):
    if not ownership.can_see_employee(db, user, employee_id):
        raise NotFoundException(resource, record_id)


def _own_attempt_or_404(attempt, user, attempt_id, db=None):
    """A quiz attempt can be opened by its learner, their direct manager and an admin; anyone else gets a 404.
    Without `db` (submitting) only the learner or an admin qualifies."""
    owner = attempt["employee_id"] if isinstance(attempt, dict) else attempt.employee_id
    if owner == user.id or ownership.is_admin(user):
        return
    if db is not None and ownership.is_direct_report(db, user, owner):
        return
    raise NotFoundException("LearningQuizAttempt", attempt_id)


@learning_router.get(
    "/courses",
    summary="List courses (paginated)",
    description="Returns a paginated list of courses, optionally filtered by search, category, status, or type."
)
def list_courses(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    page: int = Query(1, ge=1, description="Page number"),
    per_page: int = Query(20, ge=1, le=200, description="Results per page"),
    search: Optional[str] = Query(None, description="Search by course name, category or provider"),
    category: Optional[str] = Query(None, description="Filter by category"),
    status: Optional[str] = Query(None, description="Filter by status"),
    course_type: Optional[str] = Query(None, description="Filter by course type"),
    details: Optional[str] = Query(None, pattern="^(complete|incomplete)$",
                                   description="complete / incomplete: courses with all, or missing some, required details"),
):
    # learners only ever see courses that are switched on; an inactive or half-prepared course is for admins only
    if _is_learner(current_user):
        status = "active"
    return learning_service.get_courses(db, page, per_page, search, category, status, course_type,
                                        organization_id=current_user.organization_id, details=details)


@learning_router.post(
    "/courses",
    response_model=CourseResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a course",
)
def create_course(
    data: CourseCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_course(db, data, created_by=current_user.id, organization_id=current_user.organization_id)


@learning_router.get(
    "/courses/{course_id}",
    response_model=CourseResponse,
    summary="Get a course by ID",
)
def get_course(
    course_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    course = learning_service.get_course_by_id(db, course_id, organization_id=current_user.organization_id)
    if _is_learner(current_user) and course.status != "active":
        from app.core.exceptions import NotFoundException
        raise NotFoundException("LearningCourse", course_id)
    return course


@learning_router.put(
    "/courses/{course_id}",
    response_model=CourseResponse,
    summary="Update a course",
    dependencies=[Depends(get_current_admin)],
)
def update_course(
    course_id: int,
    data: CourseUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_course(db, course_id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/courses/{course_id}",
    response_model=SuccessResponse,
    summary="Delete a course",
    dependencies=[Depends(get_current_admin)],
)
def delete_course(
    course_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_course(db, course_id, organization_id=current_user.organization_id)
    return {"message": f"Course {course_id} has been deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# ENROLLMENTS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.post(
    "/courses/{course_id}/assign",
    summary="Assign a course to employees",
    description="Enrolls each chosen employee (once) and adds them to the course's open training programs that have room. "
                "They are notified and see the course and its assessments under Learning.",
    dependencies=[Depends(get_current_admin)],
)
def assign_course(
    course_id: int,
    data: CourseAssign,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.assign_course(db, course_id, data.employee_ids, current_user.organization_id, data.notes)


@learning_router.get(
    "/enrollments",
    summary="List enrollments (paginated)",
    description="Returns paginated enrollments, optionally filtered by employee, course, or status."
)
def list_enrollments(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    page: int = Query(1, ge=1, description="Page number"),
    per_page: int = Query(20, ge=1, le=200, description="Results per page"),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
    course_id: Optional[int] = Query(None, description="Filter by course ID"),
    status: Optional[str] = Query(None, description="Filter by enrollment status"),
):
    return learning_service.get_enrollments(db, page, per_page, None, course_id, status, organization_id=current_user.organization_id,
                                            employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id))


@learning_router.post(
    "/enrollments",
    response_model=EnrollmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an enrollment",
)
def create_enrollment(
    data: EnrollmentCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    # an employee or manager can enroll only themselves; an admin can enroll anyone working in the organization (audit L2)
    data = data.model_copy(update={"employee_id": ownership.on_behalf_employee_id(current_user, data.employee_id)})
    # a learner enrolls from the catalogue, which lists active courses only; an admin may also enroll people in a draft course
    return learning_service.create_enrollment(db, data, organization_id=current_user.organization_id,
                                              self_service=not ownership.is_admin(current_user))


@learning_router.get(
    "/enrollments/{id}",
    response_model=EnrollmentResponse,
    summary="Get an enrollment by ID",
)
def get_enrollment(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    enrollment = learning_service.get_enrollment_by_id(db, id, organization_id=current_user.organization_id)
    _visible_or_404(db, current_user, enrollment.employee_id, "LearningEnrollment", id)
    return enrollment


@learning_router.put(
    "/enrollments/{id}",
    response_model=EnrollmentResponse,
    summary="Update an enrollment",
    dependencies=[Depends(get_current_admin)],
)
def update_enrollment(
    id: int,
    data: EnrollmentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_enrollment(db, id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/enrollments/{id}",
    response_model=SuccessResponse,
    summary="Delete an enrollment",
    dependencies=[Depends(get_current_admin)],
)
def delete_enrollment(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_enrollment(db, id, organization_id=current_user.organization_id)
    return {"message": f"Enrollment {id} has been deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# LEARNING PATHS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/paths",
    summary="List all learning paths",
    description="Returns all learning paths with their items."
)
def list_learning_paths(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.get_learning_paths(db, organization_id=current_user.organization_id)


@learning_router.post(
    "/paths",
    response_model=LearningPathResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a learning path",
)
def create_learning_path(
    data: LearningPathCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_learning_path(db, data, created_by=current_user.id, organization_id=current_user.organization_id)


@learning_router.get(
    "/paths/{path_id}",
    response_model=LearningPathResponse,
    summary="Get a learning path by ID",
)
def get_learning_path(
    path_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.get_learning_path_by_id(db, path_id, organization_id=current_user.organization_id)


@learning_router.put(
    "/paths/{path_id}",
    response_model=LearningPathResponse,
    summary="Update a learning path",
    dependencies=[Depends(get_current_admin)],
)
def update_learning_path(
    path_id: int,
    data: LearningPathUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_learning_path(db, path_id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/paths/{path_id}",
    response_model=SuccessResponse,
    summary="Delete a learning path",
    dependencies=[Depends(get_current_admin)],
)
def delete_learning_path(
    path_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_learning_path(db, path_id, organization_id=current_user.organization_id)
    return {"message": f"Learning path {path_id} has been deleted successfully."}


@learning_router.post(
    "/paths/{path_id}/items",
    response_model=LearningPathItemResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an item to a learning path",
    dependencies=[Depends(get_current_admin)],
)
def add_path_item(
    path_id: int,
    data: LearningPathItemCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.add_path_item(db, path_id, data, organization_id=current_user.organization_id)


@learning_router.put(
    "/paths/{path_id}/items/{item_id}",
    response_model=LearningPathItemResponse,
    summary="Update a learning path item",
    dependencies=[Depends(get_current_admin)],
)
def update_path_item(
    path_id: int,
    item_id: int,
    data: LearningPathItemCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_path_item(db, path_id, item_id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/paths/{path_id}/items/{item_id}",
    response_model=SuccessResponse,
    summary="Remove an item from a learning path",
    dependencies=[Depends(get_current_admin)],
)
def remove_path_item(
    path_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.remove_path_item(db, path_id, item_id, organization_id=current_user.organization_id)
    return {"message": f"Item {item_id} has been removed from learning path {path_id}."}


# ════════════════════════════════════════════════════════════════════════════
# CERTIFICATIONS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/certifications",
    response_model=list[CertificationResponse] | Page[CertificationResponse],
    summary="List certifications",
    description="Returns all certifications, optionally filtered by employee ID."
)
def list_certifications(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return learning_service.get_certifications(db, None, organization_id=current_user.organization_id, page=page, per_page=per_page,
                                               employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id))


@learning_router.post(
    "/certifications",
    response_model=CertificationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a certification record",
)
def create_certification(
    data: CertificationCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_certification(db, data, created_by=current_user.id, organization_id=current_user.organization_id)


@learning_router.get(
    "/certifications/{id}",
    response_model=CertificationResponse,
    summary="Get a certification by ID",
)
def get_certification(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    cert = learning_service.get_certification_by_id(db, id, organization_id=current_user.organization_id)
    _visible_or_404(db, current_user, cert.employee_id, "LearningCertification", id)
    return cert


@learning_router.put(
    "/certifications/{id}",
    response_model=CertificationResponse,
    summary="Update a certification",
    dependencies=[Depends(get_current_admin)],
)
def update_certification(
    id: int,
    data: CertificationUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_certification(db, id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/certifications/{id}",
    response_model=SuccessResponse,
    summary="Delete a certification",
    dependencies=[Depends(get_current_admin)],
)
def delete_certification(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_certification(db, id, organization_id=current_user.organization_id)
    return {"message": f"Certification {id} has been deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# SKILLS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/skills",
    response_model=list[SkillResponse] | Page[SkillResponse],
    summary="List skills",
    description="Returns all skills, optionally filtered by employee ID."
)
def list_skills(
    page: Optional[int] = Query(None, ge=1, description='Page number (omit for the full list)'),
    per_page: Optional[int] = Query(None, ge=1, le=200, description='Rows per page'),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return learning_service.get_skills(db, None, organization_id=current_user.organization_id, page=page, per_page=per_page,
                                       employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id))


@learning_router.post(
    "/skills",
    response_model=SkillResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a skill record",
)
def create_skill(
    data: SkillCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_skill(db, data, organization_id=current_user.organization_id)


@learning_router.get(
    "/skills/{id}",
    response_model=SkillResponse,
    summary="Get a skill by ID",
)
def get_skill(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    skill = learning_service.get_skill_by_id(db, id, organization_id=current_user.organization_id)
    _visible_or_404(db, current_user, skill.employee_id, "LearningSkill", id)
    return skill


@learning_router.put(
    "/skills/{id}",
    response_model=SkillResponse,
    summary="Update a skill",
    dependencies=[Depends(get_current_admin)],
)
def update_skill(
    id: int,
    data: SkillUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_skill(db, id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/skills/{id}",
    response_model=SuccessResponse,
    summary="Delete a skill",
    dependencies=[Depends(get_current_admin)],
)
def delete_skill(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_skill(db, id, organization_id=current_user.organization_id)
    return {"message": f"Skill {id} has been deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# ASSESSMENTS & QUESTIONS (static paths first)
# ════════════════════════════════════════════════════════════════════════════

@learning_router.post(
    "/assessments/start",
    response_model=QuizAttemptResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a quiz attempt",
)
def start_quiz(
    data: QuizAttemptStart,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if not ownership.is_admin(current_user):
        data = data.model_copy(update={"employee_id": current_user.id})     # a learner can only start a quiz for themselves
    return learning_service.start_quiz(db, data, organization_id=current_user.organization_id)


@learning_router.get(
    "/assessments/review-queue",
    response_model=list[QuizAttemptResponse],
    summary="Quiz attempts waiting for essay grading",
    description="Admin only. Submitted attempts with status pending_review in the organization, oldest first, optionally for one assessment.",
)
def quiz_review_queue(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    assessment_id: Optional[int] = Query(None, description="Only this assessment's attempts"),
):
    return learning_service.get_attempts_awaiting_review(db, organization_id=current_user.organization_id, assessment_id=assessment_id)


@learning_router.get(
    "/assessments/attempts/{attempt_id}",
    response_model=QuizAttemptResponse,
    summary="Get a quiz attempt by ID",
)
def get_quiz_attempt(
    attempt_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    attempt = learning_service.get_quiz_attempt_by_id(db, attempt_id, organization_id=current_user.organization_id)
    _own_attempt_or_404(attempt, current_user, attempt_id, db)
    return attempt


@learning_router.post(
    "/assessments/attempts/{attempt_id}/grade",
    response_model=QuizAttemptResponse,
    summary="Grade the essay answers of a quiz attempt",
    description="Admin only. Marks every essay question of an attempt that is waiting for review (status pending_review) "
                "with points from 0 to the question's maximum; the attempt is then scored and completed.",
)
def grade_quiz_attempt(
    attempt_id: int,
    data: QuizAttemptGrade,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.grade_quiz_attempt(db, attempt_id, data.essay_points, organization_id=current_user.organization_id)


@learning_router.get(
    "/assessments",
    response_model=list[AssessmentResponse],
    summary="List assessments",
    description="Returns all assessments, optionally filtered by course ID."
)
def list_assessments(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    course_id: Optional[int] = Query(None, description="Filter by course ID"),
):
    return learning_service.get_assessments(db, course_id, organization_id=current_user.organization_id, active_only=_is_learner(current_user))


@learning_router.post(
    "/assessments",
    response_model=AssessmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an assessment",
)
def create_assessment(
    data: AssessmentCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_assessment(db, data, created_by=current_user.id, organization_id=current_user.organization_id)


@learning_router.get(
    "/assessments/{id}",
    response_model=AssessmentResponse,
    summary="Get an assessment by ID",
)
def get_assessment(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    assessment = learning_service.get_assessment_detail(db, id, organization_id=current_user.organization_id)
    if _is_learner(current_user) and (not assessment["is_active"] or not assessment["questions_count"]):
        from app.core.exceptions import NotFoundException
        raise NotFoundException("LearningAssessment", id)
    return assessment


@learning_router.put(
    "/assessments/{id}",
    response_model=AssessmentResponse,
    summary="Update an assessment",
    dependencies=[Depends(get_current_admin)],
)
def update_assessment(
    id: int,
    data: AssessmentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_assessment(db, id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/assessments/{id}",
    response_model=SuccessResponse,
    summary="Delete an assessment",
    dependencies=[Depends(get_current_admin)],
)
def delete_assessment(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_assessment(db, id, organization_id=current_user.organization_id)
    return {"message": f"Assessment {id} has been deleted successfully."}


# ── Assessment questions ──────────────────────────────────────────────────

@learning_router.get(
    "/assessments/{id}/questions",
    response_model=list[QuestionResponse],
    summary="List questions for an assessment",
)
def list_questions(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    questions = learning_service.get_questions(db, id, organization_id=current_user.organization_id)
    if _is_learner(current_user):
        # the answer key is for the people who write the quiz, not the people who take it
        return [{**QuestionResponse.model_validate(q).model_dump(), "correct_answer": None} for q in questions]
    return questions


@learning_router.post(
    "/assessments/{id}/questions",
    response_model=QuestionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a question to an assessment",
    dependencies=[Depends(get_current_admin)],
)
def add_question(
    id: int,
    data: QuestionCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.add_question(db, id, data, organization_id=current_user.organization_id)


@learning_router.put(
    "/assessments/{id}/questions/{q_id}",
    response_model=QuestionResponse,
    summary="Update a question",
    dependencies=[Depends(get_current_admin)],
)
def update_question(
    id: int,
    q_id: int,
    data: QuestionUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_question(db, id, q_id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/assessments/{id}/questions/{q_id}",
    response_model=SuccessResponse,
    summary="Delete a question",
    dependencies=[Depends(get_current_admin)],
)
def delete_question(
    id: int,
    q_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_question(db, id, q_id, organization_id=current_user.organization_id)
    return {"message": f"Question {q_id} has been deleted successfully."}


# ── Quiz attempts ─────────────────────────────────────────────────────────

@learning_router.post(
    "/assessments/{id}/attempts/{attempt_id}/submit",
    response_model=QuizAttemptResponse,
    summary="Submit a quiz attempt",
)
def submit_quiz(
    id: int,
    attempt_id: int,
    data: QuizAttemptSubmit,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _own_attempt_or_404(learning_service.get_quiz_attempt_by_id(db, attempt_id, organization_id=current_user.organization_id), current_user, attempt_id)
    return learning_service.submit_quiz(db, attempt_id, data, organization_id=current_user.organization_id)


@learning_router.get(
    "/assessments/{id}/attempts",
    response_model=list[QuizAttemptResponse],
    summary="List quiz attempts for an assessment",
    description="Returns all attempts for an assessment, optionally filtered by employee ID."
)
def list_quiz_attempts(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    employee_id: Optional[int] = Query(None, description="Filter by employee ID"),
):
    return learning_service.get_quiz_attempts(db, assessment_id=id, organization_id=current_user.organization_id,
                                              employee_ids=ownership.scoped_employee_filter(db, current_user, employee_id))


# ════════════════════════════════════════════════════════════════════════════
# TRAINING PROGRAMS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/programs",
    summary="List training programs (paginated)",
    description="Returns a paginated list of training programs, optionally filtered by status."
)
def list_training_programs(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    page: int = Query(1, ge=1, description="Page number"),
    per_page: int = Query(20, ge=1, le=200, description="Results per page"),
    status: Optional[str] = Query(None, description="Filter by status"),
    search: Optional[str] = Query(None, description="Search by program name, department or instructor"),
):
    return learning_service.get_training_programs(db, page, per_page, status, organization_id=current_user.organization_id,
                                                  hide_cancelled=_is_learner(current_user), search=search,
                                                  viewer_id=current_user.id if _is_learner(current_user) else None)


@learning_router.post(
    "/programs",
    response_model=TrainingProgramResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a training program",
)
def create_training_program(
    data: TrainingProgramCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_training_program(db, data, created_by=current_user.id, organization_id=current_user.organization_id)


@learning_router.get(
    "/programs/{prog_id}",
    response_model=TrainingProgramResponse,
    summary="Get a training program by ID",
)
def get_training_program(
    prog_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    program = learning_service.get_training_program_by_id(db, prog_id, organization_id=current_user.organization_id)
    if _is_learner(current_user) and program["status"] == "cancelled":
        from app.core.exceptions import NotFoundException
        raise NotFoundException("LearningTrainingProgram", prog_id)
    return program


@learning_router.put(
    "/programs/{prog_id}",
    response_model=TrainingProgramResponse,
    summary="Update a training program",
    dependencies=[Depends(get_current_admin)],
)
def update_training_program(
    prog_id: int,
    data: TrainingProgramUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_training_program(db, prog_id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/programs/{prog_id}",
    response_model=SuccessResponse,
    summary="Delete a training program",
    dependencies=[Depends(get_current_admin)],
)
def delete_training_program(
    prog_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_training_program(db, prog_id, organization_id=current_user.organization_id)
    return {"message": f"Training program {prog_id} has been deleted successfully."}


# ── Program assignments ───────────────────────────────────────────────────

@learning_router.get(
    "/programs/{prog_id}/assignments",
    summary="List assignments for a training program",
)
def list_program_assignments(
    prog_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.get_program_assignments(db, prog_id, organization_id=current_user.organization_id,
                                                    employee_ids=ownership.scoped_employee_filter(db, current_user, None))


@learning_router.post(
    "/programs/{prog_id}/assignments",
    response_model=ProgramAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assign an employee to a training program",
    dependencies=[Depends(get_current_admin)],
)
def assign_program(
    prog_id: int,
    data: ProgramAssignmentCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    data = data.model_copy(update={"program_id": prog_id})              # the program in the URL, never one named in the body
    return learning_service.assign_program(db, data, organization_id=current_user.organization_id)


@learning_router.put(
    "/programs/{prog_id}/assignments/{assign_id}",
    response_model=ProgramAssignmentResponse,
    summary="Update a program assignment",
    dependencies=[Depends(get_current_admin)],
)
def update_program_assignment(
    prog_id: int,
    assign_id: int,
    data: ProgramAssignmentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_program_assignment(db, assign_id, data, organization_id=current_user.organization_id, program_id=prog_id)


@learning_router.delete(
    "/programs/{prog_id}/assignments/{assign_id}",
    response_model=SuccessResponse,
    summary="Remove a program assignment",
    dependencies=[Depends(get_current_admin)],
)
def remove_program_assignment(
    prog_id: int,
    assign_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.remove_program_assignment(db, assign_id, organization_id=current_user.organization_id, program_id=prog_id)
    return {"message": f"Assignment {assign_id} has been removed successfully."}


# ════════════════════════════════════════════════════════════════════════════
# CALENDAR EVENTS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/calendar",
    response_model=list[CalendarEventResponse],
    summary="List calendar events",
    description="Returns calendar events, optionally filtered by date range."
)
def list_calendar_events(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
    start_date: Optional[date] = Query(None, description="Filter events starting from this date"),
    end_date: Optional[date] = Query(None, description="Filter events up to this date"),
):
    return learning_service.get_calendar_events(db, start_date, end_date, organization_id=current_user.organization_id)


@learning_router.post(
    "/calendar",
    response_model=CalendarEventResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a calendar event",
)
def create_calendar_event(
    data: CalendarEventCreate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.create_calendar_event(db, data, created_by=current_user.id, organization_id=current_user.organization_id)


@learning_router.get(
    "/calendar/{id}",
    response_model=CalendarEventResponse,
    summary="Get a calendar event by ID",
)
def get_calendar_event(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.get_calendar_event_by_id(db, id, organization_id=current_user.organization_id)


@learning_router.put(
    "/calendar/{id}",
    response_model=CalendarEventResponse,
    summary="Update a calendar event",
    dependencies=[Depends(get_current_admin)],
)
def update_calendar_event(
    id: int,
    data: CalendarEventUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return learning_service.update_calendar_event(db, id, data, organization_id=current_user.organization_id)


@learning_router.delete(
    "/calendar/{id}",
    response_model=SuccessResponse,
    summary="Delete a calendar event",
    dependencies=[Depends(get_current_admin)],
)
def delete_calendar_event(
    id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    learning_service.delete_calendar_event(db, id, organization_id=current_user.organization_id)
    return {"message": f"Calendar event {id} has been deleted successfully."}


# ════════════════════════════════════════════════════════════════════════════
# LEARNING REPORTS
# ════════════════════════════════════════════════════════════════════════════

@learning_router.get(
    "/reports/course-completion",
    summary="Course completion report",
    description="Returns completion stats grouped by course.",
)
def course_completion_report(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    start_date: Optional[date] = Query(None, description="Count only enrollments made on or after this day"),
    end_date: Optional[date] = Query(None, description="Count only enrollments made on or before this day"),
):
    return learning_service.get_course_completion_report(db, current_user.organization_id, start_date, end_date)


@learning_router.get(
    "/reports/course-completion/csv",
    summary="Export course completion report as CSV",
)
def export_course_completion_report_csv(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    start_date: Optional[date] = Query(None, description="Count only enrollments made on or after this day"),
    end_date: Optional[date] = Query(None, description="Count only enrollments made on or before this day"),
):
    csv_data = learning_service.export_course_completion_csv(db, current_user.organization_id, start_date, end_date)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=course_completion.csv"}
    )


@learning_router.get(
    "/reports/course-completion/excel",
    summary="Export course completion report as Excel",
)
def export_course_completion_report_excel(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
    start_date: Optional[date] = Query(None, description="Count only enrollments made on or after this day"),
    end_date: Optional[date] = Query(None, description="Count only enrollments made on or before this day"),
):
    xlsx_data = learning_service.export_course_completion_excel(db, current_user.organization_id, start_date, end_date)
    return Response(
        content=xlsx_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=course_completion.xlsx"}
    )


@learning_router.get(
    "/reports/certifications",
    response_model=list[CertificationResponse],
    summary="Certification report",
    description="Returns all certification records.",
)
def certification_report(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.get_certifications(db, organization_id=current_user.organization_id)


@learning_router.get(
    "/reports/certifications/csv",
    summary="Export certifications report as CSV",
)
def export_certifications_report_csv(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    csv_data = learning_service.export_certifications_csv(db, current_user.organization_id)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=certifications.csv"}
    )


@learning_router.get(
    "/reports/certifications/excel",
    summary="Export certifications report as Excel",
)
def export_certifications_report_excel(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    xlsx_data = learning_service.export_certifications_excel(db, current_user.organization_id)
    return Response(
        content=xlsx_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=certifications.xlsx"}
    )


@learning_router.get(
    "/reports/skill-gap",
    summary="Skill gap analysis",
    description="Returns skill gap analysis across employees.",
)
def skill_gap_report(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    return learning_service.get_skill_gap_analysis(db, current_user.organization_id)


@learning_router.get(
    "/reports/skill-gap/csv",
    summary="Export skill gap report as CSV",
)
def export_skill_gap_report_csv(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    csv_data = learning_service.export_skill_gap_csv(db, current_user.organization_id)
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=skill_gap.csv"}
    )


@learning_router.get(
    "/reports/skill-gap/excel",
    summary="Export skill gap report as Excel",
)
def export_skill_gap_report_excel(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_admin),
):
    xlsx_data = learning_service.export_skill_gap_excel(db, current_user.organization_id)
    return Response(
        content=xlsx_data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=skill_gap.xlsx"}
    )
