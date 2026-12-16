# Phase 1B — State-Changing GET Route Audit

## Confirmed GET routes performing DB mutations (all converted to POST)

| Route | Function | Mutation | Callers |
|---|---|---|---|
| GET /approve/<id> | approve | users.approved=1 | admin_dashboard, admin_users |
| GET /delete_user/<id> | delete_user | DELETE user | admin_users, view_user |
| GET /copy_exam/<exam_id> | copy_exam | INSERT exam+questions | faculty_dashboard, faculty_exams |
| GET /launch_exam/<exam_id> | launch_exam | UPDATE exam status | faculty_dashboard, faculty_exams, add_questions, preview_exam, student/classroom_detail |
| GET /publish_result/<exam_id> | publish_result | UPDATE results published | (faculty flow) |
| GET /publish_results/<exam_id> | publish_results | UPDATE submissions published | faculty_dashboard, view_questions |
| GET /delete_exam/<exam_id> | delete_exam | DELETE exam+data | faculty_dashboard, faculty_exams, student/classroom_detail |
| GET /delete_question/<id>/<exam_id> | delete_question | DELETE question | add_questions, edit_questions, view_questions |
| GET /delete_bank_question/<id> | delete_bank_question | DELETE bank question | question_bank |
| GET /classrooms/<cid>/remove/<sid> | remove_from_classroom | DELETE membership | student/classroom_detail |
| GET /classrooms/<cid>/delete | delete_classroom | DELETE classroom | student/classroom_detail |
| GET /admin/classrooms/<cid>/delete | admin_delete_classroom | DELETE classroom | admin classroom pages |
| GET /admin/exams/<eid>/delete | admin_delete_exam | DELETE exam | admin_exams |
| GET /faculty/archive/restore_classroom/<cid> | restore_classroom | UPDATE archived flag | faculty_archive |
| GET /faculty/archive/restore_exam/<eid> | restore_exam | UPDATE archived flag | faculty_archive |
| GET /faculty/archive/delete_classroom/<cid> | permanently_delete_classroom | DELETE classroom | faculty_archive (deleteModal) |
| GET /faculty/archive/delete_exam/<eid> | permanently_delete_exam | DELETE exam | faculty_archive (deleteModal) |

Read-only GETs (exports, reports, pages) intentionally unchanged.
/logout left as GET (session-only, standard practice).
