import unittest

from app import (
    CareerAssessmentRequest,
    CareerAnalysis,
    CareerPathRequest,
    CareerPathResponse,
    LearningHubRequest,
    LearningHubResponse,
    RoadmapPhase,
    SkillAnalyzerRequest,
    SkillAnalyzerResponse,
    SkillBenchmark,
    SkillInput,
    SkillPriorityGap,
    WarningItem,
    RecommendationItem,
    _personalize_early_analysis,
    _personalize_skill_analyzer,
    _personalize_career_path,
    _personalize_learning_hub,
    _skill_gap_summary,
)


def sample_skills():
    return [
        SkillInput(name="Communication", rating=2),
        SkillInput(name="Problem solving", rating=2),
        SkillInput(name="Python / Programming", rating=3),
        SkillInput(name="Data analysis", rating=3),
        SkillInput(name="Teamwork", rating=3),
        SkillInput(name="Digital literacy", rating=4),
        SkillInput(name="Figma", rating=2),
    ]


class PersonalizationRegressionTests(unittest.TestCase):
    def test_skill_gap_summary_weights_core_skills_and_excludes_optional_and_unmapped(self):
        payload = SkillAnalyzerRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            skills=[
                SkillInput(name="SQL", rating=1),
                SkillInput(name="Data analysis", rating=3),
                SkillInput(name="Figma", rating=1),
                SkillInput(name="Marine biology", rating=2),
            ],
        )
        result = SkillAnalyzerResponse(
            overall_fit="Example.",
            career_match_percent=50,
            strengths=["Data analysis"],
            priority_gaps=[],
            benchmarks=[
                SkillBenchmark(skill="SQL", current_rating=1, target_rating=3,
                               status="Priority Gap", advice="Practice SQL."),
                SkillBenchmark(skill="Data analysis", current_rating=3, target_rating=3,
                               status="Meets target", advice="Maintain data analysis."),
                SkillBenchmark(skill="Figma", current_rating=1, target_rating=1,
                               status="Optional", advice="Optional tool."),
                SkillBenchmark(skill="Marine biology", current_rating=2, target_rating=3,
                               status="Not mapped", advice="No curated benchmark."),
            ],
            roadmap_30_days=["Baseline", "Practice", "Review"],
            roadmap_60_days=["Build", "Apply", "Review"],
        )
        summary = _skill_gap_summary(payload, result)
        self.assertEqual(summary["assessed_relevant_skills"], 2)
        self.assertEqual(summary["core_skills"], 1)
        self.assertEqual(summary["skills_at_target"], 1)
        self.assertEqual(summary["priority_gap_skills"], 1)
        self.assertEqual(summary["optional_skills"], 1)
        self.assertEqual(summary["unmapped_skills"], 1)
        self.assertEqual(summary["weighted_gap_percent"], 50)
        self.assertIn("Core skills carry weight 3", summary["method_note"])

    def test_skill_gap_summary_does_not_invent_a_weighted_score_for_unmapped_role(self):
        payload = SkillAnalyzerRequest(
            career="Marine Biologist",
            experience="Beginner / Student",
            skills=[SkillInput(name="Observation", rating=3)],
        )
        result = SkillAnalyzerResponse(
            overall_fit="Example.",
            career_match_percent=60,
            strengths=["Observation"],
            priority_gaps=[],
            benchmarks=[
                SkillBenchmark(skill="Observation", current_rating=3, target_rating=3,
                               status="Meets target", advice="Keep a field notebook."),
            ],
            roadmap_30_days=["Field notes", "Observe", "Review"],
            roadmap_60_days=["Compare", "Document", "Present"],
        )
        summary = _skill_gap_summary(payload, result)
        self.assertIsNone(summary["weighted_gap_percent"])
        self.assertEqual(summary["unmapped_skills"], 1)
        self.assertIn("No submitted skills have a curated", summary["method_note"])

    def test_early_detection_prioritizes_role_core_skills_and_ignores_optional_figma(self):
        payload = CareerAssessmentRequest(
            education="Undergraduate",
            field="Computer Science",
            career="Software Developer",
            experience="Beginner / Student",
            skills=sample_skills(),
        )
        analysis = CareerAnalysis(
            readiness_score=50,
            career_match_percent=50,
            skills_to_improve_count=0,
            summary="Generic summary.",
            early_warnings=[
                WarningItem(title="Generic", detail="Generic.", severity="low")
            ],
            recommendations=[
                RecommendationItem(title="Generic task", detail="Generic detail."),
                RecommendationItem(title="Generic task 2", detail="Generic detail 2."),
            ],
        )

        result = _personalize_early_analysis(payload, analysis)

        self.assertIn("Problem solving", result.summary)
        self.assertEqual(result.early_warnings[0].title, "Problem solving development priority")
        self.assertFalse(any("Figma" in item.title for item in result.early_warnings))
        self.assertGreaterEqual(len(result.recommendations), 2)
        self.assertTrue(0 <= result.readiness_score <= 100)
        self.assertTrue(0 <= result.career_match_percent <= 100)

    def test_skill_analyzer_returns_one_benchmark_per_submitted_skill_and_consistent_status(self):
        payload = SkillAnalyzerRequest(
            career="Software Developer",
            experience="Beginner / Student",
            skills=sample_skills(),
        )
        result = SkillAnalyzerResponse(
            overall_fit="Generic fit.",
            career_match_percent=50,
            strengths=["Generic strength"],
            priority_gaps=[],
            benchmarks=[
                SkillBenchmark(
                    skill=item.name,
                    current_rating=item.rating,
                    target_rating=3,
                    status="Developing",
                    advice="Generic advice.",
                )
                for item in payload.skills
            ],
            roadmap_30_days=["One", "Two", "Three"],
            roadmap_60_days=["One", "Two", "Three"],
        )

        updated = _personalize_skill_analyzer(payload, result)

        self.assertEqual([b.skill for b in updated.benchmarks], [s.name for s in payload.skills])
        for benchmark in updated.benchmarks:
            item = next(skill for skill in payload.skills if skill.name == benchmark.skill)
            gap = benchmark.target_rating - benchmark.current_rating
            from app import _skill_family, _role_skill_items
            category = next(
                entry["category"]
                for entry in _role_skill_items(payload.career, [item])
            )
            if category == "optional":
                expected = "Optional"
            elif category is None:
                expected = "Not mapped"
            elif gap < 0:
                expected = "Above target"
            elif gap == 0:
                expected = "Meets target"
            elif gap == 1:
                expected = "Developing"
            else:
                expected = "Priority Gap"
            self.assertEqual(benchmark.status, expected)
        figma = next(item for item in updated.benchmarks if item.skill == "Figma")
        self.assertEqual(figma.status, "Optional")
        self.assertTrue(any("Figma" not in gap.skill for gap in updated.priority_gaps))
        self.assertTrue(updated.priority_gaps)
        self.assertTrue(all(g.skill in [s.name for s in payload.skills] for g in updated.priority_gaps))
        self.assertGreaterEqual(len(updated.roadmap_30_days), 3)
        self.assertGreaterEqual(len(updated.roadmap_60_days), 3)

    def test_career_path_uses_profile_skills_and_builds_three_phases(self):
        payload = CareerPathRequest(
            education="Undergraduate",
            field="Computer Science",
            career="Software Developer",
            experience="Beginner / Student",
            skills=sample_skills(),
        )
        result = CareerPathResponse(
            target_role="Software Developer",
            next_roles=["Role A", "Role B"],
            positioning_note="Generic positioning.",
            phases=[
                RoadmapPhase(phase=f"Phase {i}", duration="Weeks 1-2", focus="Generic", milestones=["A", "B"])
                for i in range(1, 4)
            ],
        )

        updated = _personalize_career_path(payload, result)

        self.assertEqual(len(updated.phases), 3)
        self.assertIn("Problem solving", updated.positioning_note)
        self.assertEqual(updated.phases[0].phase, "Phase 1: Close the highest-priority skill gaps")
        self.assertTrue(all(len(phase.milestones) >= 2 for phase in updated.phases))
        self.assertTrue(any("portfolio" in role.casefold() or "developer" in role.casefold() for role in updated.next_roles))

    def test_career_path_without_ratings_builds_a_transparent_role_foundation_plan(self):
        payload = CareerPathRequest(
            education="Undergraduate",
            field="Computer Science",
            career="Data Analyst",
            experience="Beginner / Student",
            skills=[],
        )
        result = CareerPathResponse(
            target_role="Data Analyst",
            next_roles=["Generic role A", "Generic role B"],
            positioning_note="Generic positioning.",
            phases=[
                RoadmapPhase(
                    phase=f"Phase {i}",
                    duration="Weeks 1-2",
                    focus="Generic focus",
                    milestones=["Generic milestone one", "Generic milestone two"],
                )
                for i in range(1, 4)
            ],
        )

        updated = _personalize_career_path(payload, result)

        self.assertEqual(len(updated.phases), 3)
        self.assertEqual(
            updated.phases[0].phase,
            "Phase 1: Establish a practical skills baseline",
        )
        self.assertIn("No role-relevant skills were rated", updated.positioning_note)
        self.assertIn("Data analysis", updated.positioning_note)
        self.assertTrue(all(len(phase.milestones) >= 2 for phase in updated.phases))

    def test_career_path_does_not_assume_seniority_from_three_plus_years(self):
        payload = CareerPathRequest(
            education="Graduate",
            field="Computer Science",
            career="Data Analyst",
            experience="3+ years",
            skills=sample_skills(),
        )
        result = CareerPathResponse(
            target_role="Data Analyst",
            next_roles=["Generic role A", "Generic role B"],
            positioning_note="Generic positioning.",
            phases=[
                RoadmapPhase(
                    phase=f"Phase {i}",
                    duration="Weeks 1-2",
                    focus="Generic focus",
                    milestones=["Generic milestone one", "Generic milestone two"],
                )
                for i in range(1, 4)
            ],
        )

        updated = _personalize_career_path(payload, result)

        self.assertEqual(updated.next_roles, [
            "Data Analyst",
            "Product Analyst",
            "Business Intelligence Analyst",
        ])
        self.assertFalse(any(
            "Senior" in role or "Lead" in role
            for role in updated.next_roles
        ))
        self.assertEqual(updated.phases[0].duration, "Weeks 1-2")

    def test_marketing_custom_skill_is_recognized_and_prioritized(self):
        from app import _skill_family, _role_skill_items

        self.assertEqual(_skill_family("SEO"), "digital_marketing")
        self.assertEqual(_skill_family("Google Ads"), "digital_marketing")
        items = _role_skill_items(
            "Digital Marketer",
            [SkillInput(name="SEO", rating=2), SkillInput(name="Figma", rating=1)],
        )
        self.assertEqual(items[0]["category"], "core")
        self.assertEqual(items[1]["category"], "optional")

    def test_learning_hub_uses_selected_experience_target(self):
        payload = LearningHubRequest(
            career="Software Developer",
            experience="3+ years",
            focus_area="All skill gaps",
            skills=[SkillInput(name="Problem solving", rating=2),
                    SkillInput(name="Communication", rating=4)],
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "Problem solving",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )
        updated = _personalize_learning_hub(payload, result)
        self.assertTrue(updated.modules)
        self.assertIn("3+ years", updated.plan_summary)

    def test_learning_hub_matches_sql_focus_to_submitted_data_analysis_skill(self):
        payload = LearningHubRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            focus_area="SQL",
            skills=[SkillInput(name="Data analysis", rating=2)],
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "Data analysis",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )

        updated = _personalize_learning_hub(payload, result)

        self.assertEqual(len(updated.modules), 3)
        self.assertTrue(all(module.skill_focus == "SQL" for module in updated.modules))
        self.assertIn("Data analysis rating (2/5)", updated.plan_summary)
        self.assertNotIn("did not match a submitted skill", updated.plan_summary)
        self.assertTrue(all(module.level == "Beginner" for module in updated.modules))

    def test_learning_hub_builds_foundation_plan_without_skill_ratings(self):
        payload = LearningHubRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            focus_area="All skill gaps",
            skills=[],
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "Data analysis",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )

        updated = _personalize_learning_hub(payload, result)

        self.assertGreaterEqual(len(updated.modules), 3)
        self.assertIn("No skill ratings were supplied", updated.plan_summary)
        self.assertIn("not an assessment of your current ability", updated.plan_summary)
        self.assertTrue(all(module.level == "Beginner" for module in updated.modules))

    def test_learning_hub_modules_are_tied_to_submitted_skills(self):
        payload = LearningHubRequest(
            career="Digital Marketer",
            focus_area="All skill gaps",
            skills=sample_skills(),
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "Communication",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )

        updated = _personalize_learning_hub(payload, result)

        submitted_names = {item.name for item in payload.skills}
        self.assertGreaterEqual(len(updated.modules), 3)
        self.assertLessEqual(len(updated.modules), 5)
        self.assertTrue(all(module.skill_focus in submitted_names for module in updated.modules))
        self.assertIn("Digital Marketer", updated.plan_summary)
        self.assertEqual(len({module.title for module in updated.modules}), len(updated.modules))


    def test_learning_hub_sql_focus_creates_distinct_data_analyst_sql_modules(self):
        payload = LearningHubRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            focus_area="SQL",
            skills=[],
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "SQL",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )

        updated = _personalize_learning_hub(payload, result)

        self.assertEqual(len(updated.modules), 3)
        self.assertEqual(len({module.title for module in updated.modules}), 3)
        self.assertTrue(all(module.skill_focus == "SQL" for module in updated.modules))
        self.assertIn("starter plan", updated.plan_summary.casefold())
        combined = " ".join(
            [module.title + " " + module.project_idea + " " + " ".join(module.study_topics)
             for module in updated.modules]
        ).casefold()
        self.assertIn("where", combined)
        self.assertIn("join", combined)
        self.assertIn("group by", combined)
        self.assertIn("null", combined)
        self.assertIn("sqlite", combined)
        analysis_module = updated.modules[1].project_idea
        self.assertIn("OrderItems", analysis_module)
        self.assertIn("customer_id", analysis_module)
        self.assertIn("product_id", analysis_module)
        self.assertIn("do not join Products directly to Orders", analysis_module)
        self.assertIn("quantity * unit_price", analysis_module)


    def test_learning_hub_uses_explicit_sql_rating_over_data_analysis_rating(self):
        payload = LearningHubRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            focus_area="SQL",
            skills=[
                SkillInput(name="Python / Programming", rating=3),
                SkillInput(name="Data analysis", rating=2),
                SkillInput(name="SQL", rating=4),
                SkillInput(name="Digital literacy", rating=4),
            ],
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "SQL",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )

        updated = _personalize_learning_hub(payload, result)

        self.assertIn("SQL rating (4/5)", updated.plan_summary)
        self.assertNotIn("Data analysis rating (2/5)", updated.plan_summary)
        self.assertTrue(all(module.level == "Intermediate" for module in updated.modules))
        self.assertIn("early-career", updated.plan_summary)
        combined = " ".join(
            module.title + " " + module.project_idea + " " + " ".join(module.study_topics)
            for module in updated.modules
        ).casefold()
        self.assertIn("subqueries", combined)
        self.assertIn("multi-table", combined)
        self.assertIn("window", combined)

    def test_learning_hub_allows_advanced_sql_for_experienced_candidate(self):
        payload = LearningHubRequest(
            career="Data Analyst",
            experience="3+ years",
            focus_area="SQL",
            skills=[
                SkillInput(name="Data analysis", rating=2),
                SkillInput(name="SQL", rating=4),
            ],
        )
        result = LearningHubResponse(
            plan_summary="Generic plan.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "SQL",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )

        updated = _personalize_learning_hub(payload, result)

        self.assertIn("SQL rating (4/5)", updated.plan_summary)
        self.assertTrue(all(module.level == "Advanced" for module in updated.modules))
        combined = " ".join(
            module.title + " " + module.project_idea + " " + " ".join(module.study_topics)
            for module in updated.modules
        ).casefold()
        self.assertIn("window functions", combined)
        self.assertIn("explain query plan", combined)
        self.assertIn("cohort", combined)


    def test_data_analyst_sql_priority_is_consistent_across_all_four_tabs(self):
        skills = [
            SkillInput(name="Python / Programming", rating=3),
            SkillInput(name="Data analysis", rating=2),
            SkillInput(name="Digital literacy", rating=4),
            SkillInput(name="SQL", rating=2),
        ]

        early_payload = CareerAssessmentRequest(
            education="Undergraduate",
            field="Computer Science",
            career="Data Analyst",
            experience="Beginner / Student",
            skills=skills,
        )
        early_result = CareerAnalysis(
            readiness_score=50,
            career_match_percent=50,
            skills_to_improve_count=0,
            summary="Generic.",
            early_warnings=[],
            recommendations=[
                RecommendationItem(title="Generic A", detail="Generic A."),
                RecommendationItem(title="Generic B", detail="Generic B."),
            ],
        )
        early = _personalize_early_analysis(early_payload, early_result)
        early_warning_names = {item.title.removesuffix(" development priority") for item in early.early_warnings}
        self.assertIn("Data analysis", early_warning_names)
        self.assertIn("SQL", early_warning_names)

        skill_payload = SkillAnalyzerRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            skills=skills,
        )
        skill_result = SkillAnalyzerResponse(
            overall_fit="Generic.",
            career_match_percent=50,
            strengths=["Generic strength"],
            priority_gaps=[],
            benchmarks=[
                SkillBenchmark(
                    skill=item.name,
                    current_rating=item.rating,
                    target_rating=3,
                    status="Developing",
                    advice="Generic advice.",
                )
                for item in skills
            ],
            roadmap_30_days=["One", "Two", "Three"],
            roadmap_60_days=["One", "Two", "Three"],
        )
        skill = _personalize_skill_analyzer(skill_payload, skill_result)
        skill_gap_names = {item.skill for item in skill.priority_gaps}
        self.assertIn("Data analysis", skill_gap_names)
        self.assertIn("SQL", skill_gap_names)
        sql_benchmark = next(item for item in skill.benchmarks if item.skill == "SQL")
        self.assertEqual(sql_benchmark.status, "Developing")
        self.assertEqual(sql_benchmark.target_rating, 3)
        # The Early Detection dashboard and Skill Analyzer must use the same
        # role-weighted self-rating score and career-match calculation.
        from app import _current_skill_score
        self.assertEqual(early.readiness_score, _current_skill_score("Data Analyst", skills))
        self.assertEqual(early.career_match_percent, skill.career_match_percent)

        path_payload = CareerPathRequest(
            education="Undergraduate",
            field="Computer Science",
            career="Data Analyst",
            experience="Beginner / Student",
            skills=skills,
        )
        path_result = CareerPathResponse(
            target_role="Data Analyst",
            next_roles=["Role A", "Role B"],
            positioning_note="Generic.",
            phases=[
                RoadmapPhase(
                    phase=f"Phase {i}",
                    duration="Weeks 1-2",
                    focus="Generic focus",
                    milestones=["Milestone A", "Milestone B"],
                )
                for i in range(1, 4)
            ],
        )
        path = _personalize_career_path(path_payload, path_result)
        self.assertIn("Data analysis", path.positioning_note)
        self.assertIn("SQL", path.positioning_note)
        self.assertIn("SQL", path.phases[0].focus)
        self.assertIn("Data analysis", path.phases[0].focus)

        learning_payload = LearningHubRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            focus_area="SQL",
            skills=skills,
        )
        learning_result = LearningHubResponse(
            plan_summary="Generic.",
            modules=[
                {
                    "title": f"Generic module {i}",
                    "skill_focus": "SQL",
                    "estimated_hours": 5,
                    "level": "Beginner",
                    "project_idea": "Generic project.",
                    "study_topics": ["Topic one", "Topic two"],
                }
                for i in range(1, 4)
            ],
        )
        learning = _personalize_learning_hub(learning_payload, learning_result)
        self.assertIn("SQL rating (2/5)", learning.plan_summary)
        self.assertTrue(all(module.skill_focus == "SQL" for module in learning.modules))
        self.assertTrue(all(module.level == "Beginner" for module in learning.modules))


    def test_data_analyst_skill_advice_matches_each_submitted_skill_family(self):
        skills = [
            SkillInput(name="Python / Programming", rating=3),
            SkillInput(name="Data analysis", rating=2),
            SkillInput(name="Digital literacy", rating=4),
            SkillInput(name="SQL", rating=2),
        ]
        payload = SkillAnalyzerRequest(
            career="Data Analyst",
            experience="Beginner / Student",
            skills=skills,
        )
        result = SkillAnalyzerResponse(
            overall_fit="Generic.",
            career_match_percent=50,
            strengths=["Placeholder strength"],
            priority_gaps=[],
            benchmarks=[
                SkillBenchmark(
                    skill=skill.name,
                    current_rating=skill.rating,
                    target_rating=3,
                    status="Developing",
                    advice="Generic advice.",
                )
                for skill in skills
            ],
            roadmap_30_days=["One", "Two", "Three"],
            roadmap_60_days=["One", "Two", "Three"],
        )

        updated = _personalize_skill_analyzer(payload, result)
        advice = {benchmark.skill: benchmark.advice for benchmark in updated.benchmarks}

        self.assertIn("Write a reproducible data-cleaning script", advice["Python / Programming"])
        self.assertIn("Complete a small end-to-end data analysis", advice["Data analysis"])
        self.assertIn("Build a traceable spreadsheet analysis", advice["Digital literacy"])
        self.assertIn("Write and validate SQL queries", advice["SQL"])

        benchmark_by_skill = {benchmark.skill: benchmark for benchmark in updated.benchmarks}
        self.assertEqual(benchmark_by_skill["Digital literacy"].target_rating, 2)
        self.assertEqual(benchmark_by_skill["Digital literacy"].status, "Above target")
        self.assertEqual(benchmark_by_skill["Python / Programming"].target_rating, 3)
        self.assertEqual(benchmark_by_skill["Python / Programming"].status, "Meets target")

        self.assertEqual(
            len({advice[skill.name] for skill in skills}),
            len(skills),
            "Each assessed skill should receive its own skill-family action, not a copied recommendation.",
        )


if __name__ == "__main__":
    unittest.main()
