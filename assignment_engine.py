# assignment_engine.py
import random as rnd
import models


def normalize_language(lang):
    if not lang:
        return None
    mapping = {
        'ingilizce': 'English', 'english': 'English',
        'almanca': 'German', 'german': 'German',
        'türkçe': 'Turkish', 'turkce': 'Turkish', 'turkish': 'Turkish',
        'fransızca': 'French', 'fransizca': 'French', 'french': 'French',
        'ispanyolca': 'Spanish', 'i̇spanyolca': 'Spanish', 'spanish': 'Spanish',
    }
    key = lang.strip().lower().replace('\u0307', '')
    return mapping.get(key, lang.strip())


def assign_students_random(students, classrooms):
    if not classrooms:
        return {}, list(students)
    students = list(students)
    rnd.shuffle(students)
    total = len(students)
    n = len(classrooms)
    base = total // n
    extra = total % n
    sorted_rooms = sorted(classrooms, key=lambda c: c.capacity, reverse=True)
    assignments = {}
    remaining = list(students)
    extra_left = extra
    for room in sorted_rooms:
        if not remaining:
            break
        target = base + (1 if extra_left > 0 else 0)
        if extra_left > 0:
            extra_left -= 1
        take = min(target, room.capacity, len(remaining))
        if take > 0:
            assigned = remaining[:take]
            remaining = remaining[take:]
            assignments[room.id] = [s.id for s in assigned]
    if remaining:
        for room in sorted_rooms:
            if not remaining:
                break
            current = len(assignments.get(room.id, []))
            space = room.capacity - current
            if space > 0:
                take = min(space, len(remaining))
                assigned = remaining[:take]
                remaining = remaining[take:]
                assignments.setdefault(room.id, []).extend([s.id for s in assigned])
    return assignments, remaining


def assign_students_grouped(students, classrooms, group_attr):
    groups = {}
    for s in students:
        key = getattr(s, group_attr, 'Unknown') or 'Unknown'
        groups.setdefault(key, []).append(s)
    buildings = {}
    for c in classrooms:
        buildings.setdefault(c.building_id, []).append(c)
    building_list = []
    for bid, rooms in buildings.items():
        total_cap = sum(c.capacity for c in rooms)
        building_list.append((bid, rooms, total_cap))
    building_list.sort(key=lambda x: -x[2])
    assignments = {}
    classroom_fill = {c.id: 0 for c in classrooms}
    remaining_students = []
    sorted_groups = sorted(groups.items(), key=lambda kv: -len(kv[1]))
    for _, group_students in sorted_groups:
        group_queue = list(group_students)
        for bid, rooms, _cap in building_list:
            if not group_queue:
                break
            remaining_cap = sum(c.capacity - classroom_fill[c.id] for c in rooms)
            if remaining_cap == 0:
                continue
            for room in rooms:
                if not group_queue:
                    break
                space = room.capacity - classroom_fill[room.id]
                if space <= 0:
                    continue
                take = min(space, len(group_queue))
                assigned = group_queue[:take]
                group_queue = group_queue[take:]
                assignments.setdefault(room.id, []).extend([s.id for s in assigned])
                classroom_fill[room.id] += take
        remaining_students.extend(group_queue)
    return assignments, remaining_students


def assign_supervisors(buildings_used, building_supervisors, proctors):
    """
    Assigns a building supervisor for each active building.
    Returns:
      - supervisor_assignments: {building_id: supervisor_id_or_proctor_id}
      - remaining_proctors: list of proctors still available for classroom duty
      - supervisor_proctor_ids: set of Proctor.id values serving as building supervisors
        (either via BuildingSupervisor.proctor_id or promoted from Proctor)
    """
    supervisor_assignments = {}
    supervisor_proctor_ids = set()
    promoted_ids = set()

    for bid in sorted(buildings_used):
        dedicated = next((s for s in building_supervisors if s.building_id == bid), None)
        if dedicated:
            supervisor_assignments[bid] = dedicated.id
            if dedicated.proctor_id is not None:
                supervisor_proctor_ids.add(dedicated.proctor_id)
            continue

        candidates = [
            p for p in proctors
            if p.preferred_building_id == bid
            and p.can_be_supervisor
            and p.id not in promoted_ids
        ]
        if candidates:
            chosen = candidates[0]
            supervisor_assignments[bid] = chosen.id
            promoted_ids.add(chosen.id)
            supervisor_proctor_ids.add(chosen.id)

    # Keep dedicated-linked proctors in the pool so they can co-proctor if needed,
    # while promoted proctors are also allowed to co-proctor (never solo) if needed.
    remaining_proctors = list(proctors)
    return supervisor_assignments, remaining_proctors, supervisor_proctor_ids


def _proctor_langs(proctor):
    return {normalize_language(l) for l in (proctor.languages or []) if l}


def _proctor_speaks(proctor, language):
    if not language:
        return False
    norm_target = normalize_language(language)
    return norm_target in _proctor_langs(proctor)


def pick_best_proctor(
    candidates,
    classroom,
    language,
    open_slots_by_building=None,
    open_slots_by_lang=None,
    supervisor_proctor_ids=None,
    allow_supervisor_proctor=True,
    supervised_building_by_proctor=None,
):
    if not candidates:
        return None
    supervisor_proctor_ids = supervisor_proctor_ids or set()
    supervised_building_by_proctor = supervised_building_by_proctor or {}

    filtered = [
        p for p in candidates
        if allow_supervisor_proctor or p.id not in supervisor_proctor_ids
    ]
    if not filtered:
        return None

    norm_lang = normalize_language(language)
    scored = []
    for p in filtered:
        score = 0.0
        p_langs = _proctor_langs(p)

        # 1. Language match
        if norm_lang:
            if norm_lang in p_langs:
                score += 25.0
                if len(p_langs) == 1:
                    score += 3.0
            else:
                score -= 20.0

        # 2. Protect proctors needed by another language that still has open slots
        if open_slots_by_lang:
            for other_lang, slots_left in open_slots_by_lang.items():
                if other_lang and other_lang != norm_lang and slots_left > 0 and other_lang in p_langs:
                    score -= 18.0

        # 3. Preferred building match
        if p.preferred_building_id is not None:
            if p.preferred_building_id == classroom.building_id:
                score += 12.0
            else:
                if open_slots_by_building and open_slots_by_building.get(p.preferred_building_id, 0) > 0:
                    score -= 5.0
                else:
                    score -= 1.0
        else:
            score += 0.5

        # 4. If proctor is also a building supervisor, prefer regular proctors first,
        # and keep the supervisor in the same building they supervise.
        if p.id in supervisor_proctor_ids:
            sup_bid = supervised_building_by_proctor.get(p.id)
            if sup_bid is not None and sup_bid != classroom.building_id:
                score -= 30.0
            else:
                score -= 6.0

        score += rnd.random() * 0.01
        scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    return scored[0][1]


def _expand_exam_into_groups(exam, students):
    """Returns a list of group dicts: {'exam', 'language', 'students'}"""
    exam_students = [s for s in students if s.exam_id == exam.id]
    if not exam_students:
        return []
    if getattr(exam, 'split_by_language', False):
        by_lang = {}
        for s in exam_students:
            lang = normalize_language(s.language) or normalize_language(exam.language) or 'Unknown'
            by_lang.setdefault(lang, []).append(s)
        return [{'exam': exam, 'language': lang, 'students': studs}
                for lang, studs in by_lang.items()]
    else:
        return [{'exam': exam, 'language': normalize_language(exam.language), 'students': exam_students}]


def generate_session_assignments(session_exams, students, classrooms, proctors, building_supervisors):
    all_groups = []
    for e in session_exams:
        all_groups.extend(_expand_exam_into_groups(e, students))

    if not all_groups:
        return [], "No students for any exam in this session", 0
    for e in session_exams:
        if e.proctors_per_classroom_default < 1:
            return [], f"Invalid proctor count for exam {e.name}", 0
    if not classrooms:
        return [], "No classrooms available", 0
    if not proctors:
        return [], "No proctors available", 0

    regular = [c for c in classrooms if not c.is_reserve]
    reserve = [c for c in classrooms if c.is_reserve]

    reg_proctors_all = [p for p in proctors if not p.is_reserve]
    lang_speaker_count = {}
    lang_building_speakers = {}
    for p in reg_proctors_all:
        for l in _proctor_langs(p):
            lang_speaker_count[l] = lang_speaker_count.get(l, 0) + 1
            if p.preferred_building_id is not None:
                key = (l, p.preferred_building_id)
                lang_building_speakers[key] = lang_building_speakers.get(key, 0) + 1

    def _group_room_priority(g):
        lang = g['language']
        speakers = lang_speaker_count.get(lang, 9999) if lang else 9999
        return (speakers, -len(g['students']))

    all_groups.sort(key=_group_room_priority)

    available_rooms = list(regular)
    for g in all_groups:
        needed = len(g['students'])
        lang = g['language']

        def _room_score_for_group(r, target_lang=lang):
            preferred_speakers = lang_building_speakers.get((target_lang, r.building_id), 0) if target_lang else 0
            return (1 if preferred_speakers > 0 else 0, preferred_speakers, r.capacity)

        available_rooms.sort(key=_room_score_for_group, reverse=True)
        chosen = []
        cap = 0
        while cap < needed and available_rooms:
            r = available_rooms.pop(0)
            chosen.append(r)
            cap += r.capacity
        g['rooms'] = chosen

    student_assignments = {}
    classroom_language = {}
    classroom_exam = {}
    overflow = []

    for g in all_groups:
        rooms = g['rooms']
        studs = g['students']
        exam = g['exam']
        lang = g['language']

        if not rooms:
            overflow.extend(studs)
            continue

        if exam.distribution_strategy == 'same_department':
            sub, leftover = assign_students_grouped(studs, rooms, 'department')
        elif exam.distribution_strategy == 'same_faculty':
            sub, leftover = assign_students_grouped(studs, rooms, 'faculty')
        else:
            sub, leftover = assign_students_random(studs, rooms)

        for cid, sids in sub.items():
            student_assignments.setdefault(cid, []).extend(sids)
            classroom_language[cid] = lang
            classroom_exam[cid] = exam
        if leftover:
            overflow.extend(leftover)

    if overflow:
        reserve_sub, leftover = assign_students_random(overflow, reserve)
        for cid, sids in reserve_sub.items():
            student_assignments.setdefault(cid, []).extend(sids)
            first_s = next((s for s in students if s.id == sids[0]), None)
            if first_s:
                classroom_language[cid] = normalize_language(first_s.language) or 'Unknown'
            classroom_exam[cid] = session_exams[0]
        if leftover:
            return [], f"Not enough capacity! {len(leftover)} students unassigned", 0

    used_cids = set(student_assignments.keys())
    for c in reserve:
        used_cids.add(c.id)

    classroom_by_id = {c.id: c for c in classrooms}

    buildings_used = set()
    for cid in used_cids:
        c = classroom_by_id.get(cid)
        if c:
            buildings_used.add(c.building_id)

    supervisor_map, proctors_after_promo, supervisor_proctor_ids = assign_supervisors(
        buildings_used, building_supervisors, proctors
    )

    # Map each supervisor-proctor to the building they supervise
    supervised_building_by_proctor = {}
    for bid, sup_id in supervisor_map.items():
        dedicated = next((s for s in building_supervisors if s.building_id == bid), None)
        if dedicated and dedicated.proctor_id is not None:
            supervised_building_by_proctor[dedicated.proctor_id] = bid
        elif not dedicated:
            supervised_building_by_proctor[sup_id] = bid

    regular_proctors = [p for p in proctors_after_promo if not p.is_reserve]
    reserve_proctors = [p for p in proctors_after_promo if p.is_reserve]

    regular_used = [cid for cid in used_cids
                    if cid in classroom_by_id and not classroom_by_id[cid].is_reserve]
    reserve_used = [cid for cid in used_cids
                    if cid in classroom_by_id and classroom_by_id[cid].is_reserve]

    def get_required(cid):
        exam = classroom_exam.get(cid)
        if exam is None:
            return 1
        return exam.proctors_per_classroom_default

    open_slots_by_building = {}
    open_slots_by_lang = {}
    for cid in regular_used:
        room = classroom_by_id[cid]
        req = get_required(cid)
        open_slots_by_building[room.building_id] = open_slots_by_building.get(room.building_id, 0) + req
        lang = classroom_language.get(cid)
        if lang:
            open_slots_by_lang[lang] = open_slots_by_lang.get(lang, 0) + req

    avail_speakers_by_lang = {}
    for p in regular_proctors:
        for l in _proctor_langs(p):
            avail_speakers_by_lang[l] = avail_speakers_by_lang.get(l, 0) + 1

    def _room_proctor_priority(cid):
        lang = classroom_language.get(cid)
        speakers = avail_speakers_by_lang.get(lang, 9999) if lang else 9999
        return (speakers, -len(student_assignments.get(cid, [])), classroom_by_id[cid].building_id, cid)

    proctor_map = {}
    available = list(regular_proctors)
    sorted_regular = sorted(regular_used, key=_room_proctor_priority)

    # Round 1: assign 1 primary proctor per active regular classroom.
    # Never place a supervisor-proctor in Round 1 so they are never alone in a room.
    for cid in sorted_regular:
        if not available:
            break
        room = classroom_by_id.get(cid)
        if not room:
            continue
        lang = classroom_language.get(cid)
        best = pick_best_proctor(
            available,
            room,
            lang,
            open_slots_by_building,
            open_slots_by_lang,
            supervisor_proctor_ids=supervisor_proctor_ids,
            allow_supervisor_proctor=False,
            supervised_building_by_proctor=supervised_building_by_proctor,
        )
        if best:
            proctor_map.setdefault(cid, []).append(best.id)
            available = [p for p in available if p.id != best.id]
            open_slots_by_building[room.building_id] = max(0, open_slots_by_building[room.building_id] - 1)
            if lang:
                open_slots_by_lang[lang] = max(0, open_slots_by_lang[lang] - 1)

    # Subsequent rounds: fill remaining proctor slots up to required count per room.
    # Supervisor-proctors are eligible ONLY when the room already has >= 1 proctor.
    max_req = max((get_required(cid) for cid in regular_used), default=0)
    for _ in range(1, max_req):
        for cid in sorted_regular:
            if not available:
                break
            current_count = len(proctor_map.get(cid, []))
            if current_count >= get_required(cid):
                continue
            room = classroom_by_id.get(cid)
            if not room:
                continue
            lang = classroom_language.get(cid)
            best = pick_best_proctor(
                available,
                room,
                lang,
                open_slots_by_building,
                open_slots_by_lang,
                supervisor_proctor_ids=supervisor_proctor_ids,
                allow_supervisor_proctor=(current_count >= 1),
                supervised_building_by_proctor=supervised_building_by_proctor,
            )
            if best:
                proctor_map.setdefault(cid, []).append(best.id)
                available = [p for p in available if p.id != best.id]
                open_slots_by_building[room.building_id] = max(0, open_slots_by_building[room.building_id] - 1)
                if lang:
                    open_slots_by_lang[lang] = max(0, open_slots_by_lang[lang] - 1)

    # Reserve classrooms: assign 1 proctor per reserve room, excluding supervisor-proctors
    # because reserve rooms only get 1 proctor.
    if reserve_used:
        pool = reserve_proctors + available
        sorted_reserve = sorted(reserve_used, key=lambda cid: (classroom_by_id[cid].building_id, cid))
        for cid in sorted_reserve:
            if not pool:
                break
            room = classroom_by_id.get(cid)
            if not room:
                continue
            lang = classroom_language.get(cid)
            best = pick_best_proctor(
                pool,
                room,
                lang,
                supervisor_proctor_ids=supervisor_proctor_ids,
                allow_supervisor_proctor=False,
                supervised_building_by_proctor=supervised_building_by_proctor,
            )
            if best:
                proctor_map.setdefault(cid, []).append(best.id)
                pool = [p for p in pool if p.id != best.id]

    # Final safety guard: ensure no supervisor-proctor is ever alone in any classroom
    extra_warning = ""
    for cid, pids in list(proctor_map.items()):
        if len(pids) == 1 and pids[0] in supervisor_proctor_ids:
            proctor_map[cid] = []
            extra_warning = " (building supervisor excluded from solo classroom duty)"

    assignments = []
    for cid in sorted(used_cids):
        c = classroom_by_id.get(cid)
        if not c:
            continue
        owning_exam = classroom_exam.get(cid) or session_exams[0]
        assignments.append(models.Assignment(
            id=0,
            exam_id=owning_exam.id,
            classroom_id=cid,
            proctor_ids=proctor_map.get(cid, []),
            student_ids=student_assignments.get(cid, []),
            is_reserve=c.is_reserve,
            building_supervisor_id=supervisor_map.get(c.building_id),
        ))

    total = sum(len(g['students']) for g in all_groups)
    total_needed = sum(get_required(cid) for cid in regular_used)
    total_assigned = sum(len(v) for v in proctor_map.values())
    if total_assigned < total_needed:
        short = total_needed - total_assigned
        return assignments, f"OK (warning: {short} proctor slots unfilled{extra_warning})", total

    return assignments, "OK", total


def generate_assignments(exam, students, classrooms, proctors, building_supervisors):
    return generate_session_assignments([exam], students, classrooms, proctors, building_supervisors)