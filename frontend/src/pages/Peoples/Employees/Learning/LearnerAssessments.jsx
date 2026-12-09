import { useMemo } from "react";
import { Award, ChevronRight, FileText } from "lucide-react";
import EmployeeStatusBadge from "../../../../components/employee/EmployeeStatusBadge";
import { attemptsLeft, awaitingReview, quizResult } from "../../../../utils/employeeLearning";

export default function LearnerAssessments({ courses, assessmentsByCourse, attemptsByAssessment, onStartQuiz }) {
  const rows = useMemo(() => {
    const courseById = new Map((courses || []).map((c) => [c.id, c]));
    const out = [];
    Object.entries(assessmentsByCourse || {}).forEach(([courseId, assessments]) => {
      const course = courseById.get(Number(courseId));
      if (!course) return;
      (assessments || []).forEach((assessment) => out.push({ course, assessment }));
    });
    return out;
  }, [courses, assessmentsByCourse]);

  if (rows.length === 0) {
    return (
      <div className="text-center py-16">
        <FileText className="w-12 h-12 text-gray-300 dark:text-[#475569] mx-auto mb-4" />
        <p className="text-base font-semibold text-gray-700 dark:text-[#cbd5e1] mb-1">No assessments yet</p>
        <p className="text-sm text-gray-400 dark:text-[#64748b]">Quizzes attached to your courses will appear here.</p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {rows.map(({ course, assessment }) => {
        const attempts = attemptsByAssessment[assessment.id] || [];
        const result = quizResult(assessment, attempts);
        const left = attemptsLeft(assessment, attempts);
        const waiting = awaitingReview(attempts);
        // BUG-17: a passed quiz can be retaken while tries remain (the best score counts); none left = no button
        const canTake = !waiting && left !== 0;
        const status = result?.passed ? "completed" : result ? "in_progress" : "not_started";

        return (
          <div key={assessment.id} className="bg-white dark:bg-[#1e293b] rounded-xl border border-gray-200 dark:border-[#334155] shadow-sm p-5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap mb-1">
                <h3 className="text-sm font-bold text-gray-900 dark:text-[#f1f5f9]">{assessment.title || course.course_name}</h3>
                <EmployeeStatusBadge status={status} />
                {result?.passed && (
                  <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                    <Award size={13} /> {result.score}%
                  </span>
                )}
              </div>
              <p className="text-xs text-gray-400 dark:text-[#94a3b8]">
                {course.course_name}
                {assessment.questions_count != null ? ` · ${assessment.questions_count} question${assessment.questions_count === 1 ? "" : "s"}` : ""}
                {assessment.duration_minutes ? ` · ${assessment.duration_minutes} min` : ""}
                {` · ${left === null ? "Unlimited tries" : left === 0 ? "No tries left" : `${left} ${left === 1 ? "try" : "tries"} left`}`}
              </p>
            </div>

            <div className="shrink-0">
              {canTake ? (
                <div className="flex flex-col items-start gap-1 sm:items-end">
                  {result?.passed && <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">Passed</span>}
                  <button
                    onClick={() => onStartQuiz(course, assessment)}
                    title={`${result ? "Retake" : "Take"} ${assessment.title || course.course_name}`}
                    className={`inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold transition-colors ${result?.passed
                      ? "border border-blue-200 bg-white text-blue-700 hover:bg-blue-50 dark:bg-transparent dark:border-blue-400/40 dark:text-blue-300"
                      : "bg-blue-600 hover:bg-blue-700 text-white"}`}
                  >
                    <FileText size={13} /> {result ? "Retake quiz" : "Take quiz"} <ChevronRight size={13} />
                  </button>
                  {result?.passed && <span className="text-[11px] text-gray-500 dark:text-[#94a3b8]">Your best score counts.</span>}
                </div>
              ) : (
                <span className="text-xs font-semibold text-gray-500 dark:text-[#94a3b8]">
                  {waiting ? "Awaiting review" : result?.passed ? "Passed" : "No tries left"}
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
