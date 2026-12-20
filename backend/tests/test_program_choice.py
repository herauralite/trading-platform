"""Isolated profile round trips. No provider, database or account credentials."""
from unittest import TestCase
from pydantic import ValidationError

from app.services.account_setup.schemas import Profile, dump


class ProgramChoiceTests(TestCase):
    def profile(self, program="pipEntry", stage="evaluation", **updates):
        choice = dict(firm="pipster", program=program)
        if program == "pipEntry" and stage == "evaluation":
            choice["edition"] = "addon"
        data = dict(status="saved", type=stage, programChoice=choice, schema_version=1,
                    size=dict(currency="USD", amount="50000"),
                    firmRules=dict(overall=dict(unit="percent", value="6")))
        if stage == "evaluation":
            data["evaluation"] = dict(phaseCount=2 if program == "pip2" else 1, currentPhase=1)
        return Profile.model_validate({**data, **updates})

    def test_no_loss_or_fake_edition(self):
        saved = dump(self.profile())
        self.assertNotIn("dailyLoss", saved["firmRules"])
        self.assertEqual(saved["programChoice"]["edition"], "addon")
        self.assertEqual(Profile.model_validate(saved).evaluation.phaseCount, 1)
        self.assertNotIn("preset", saved)

    def test_all_stages(self):
        for program in ("pip1", "pip2", "pipEntry", "pipInstant"):
            for stage in ("evaluation", "master"):
                if stage == "evaluation" and program == "pipInstant":
                    continue
                saved = dump(self.profile(program, stage))
                self.assertEqual(saved["programChoice"]["program"], program)

    def test_invalid_combinations(self):
        for fields in [
            dict(program="pipInstant"), dict(program="unknown"), dict(status="in_progress"),
            dict(programChoice=dict(firm="pipster", program="pipEntry")),
            dict(programChoice=dict(firm="unknown", program="pipEntry", edition="addon")),
            dict(preset=dict(firm="fundingpips", program="2step_pro", version="2026-12-19")),
            dict(firmRules=dict(dailyLoss=dict(unit="percent", value="3"))),
            dict(firmRules=dict(dailyReset="00:00")),
            dict(program="pip2", evaluation=dict(phaseCount=1)),
        ]:
            with self.assertRaises(ValidationError):
                self.profile(**fields)

    def test_fixed_minimum(self):
        saved = dump(self.profile("pipInstant", "master",
                                  master=dict(firmMin=dict(unit="amount", value="100"))))
        self.assertEqual(saved["master"]["firmMin"], {"unit": "amount", "value": "100"})


    def test_e8_choices(self):
        for name in ("e8One4", "e8One6", "e8Pro", "e8Classic", "e8NoDaily"):
            for stage in ("evaluation", "master"):
                choice = dict(firm="e8", program=name)
                profile = self.profile(name, stage, programChoice=choice)
                self.assertEqual(dump(profile)["programChoice"], choice)
            with self.assertRaises(ValidationError):
                self.profile(name)
        with self.assertRaises(ValidationError):
            self.profile("e8NoDaily", programChoice=dict(firm="e8", program="e8NoDaily"),
                         firmRules=dict(dailyLoss=dict(unit="percent", value="3")))

    def test_trial_is_display_only(self):
        data = dict(type="trial", status="saved", size=dict(amount="100000", currency="USD"),
                    trial=dict(target="6", daily="4", overall="6"))
        self.assertEqual(dump(Profile.model_validate(data))["trial"], data["trial"])
        for patch in (dict(type="master"), dict(trial=None), dict(status="in_progress"),
                      dict(size=None), dict(firmRules={}), dict(draft={"stage": "1"}),
                      dict(trial=dict(data["trial"], daily="0"))):
            with self.assertRaises(ValidationError):
                Profile.model_validate({**data, **patch})
        with self.assertRaises(ValidationError):
            self.profile("e8One4", programChoice=dict(firm="e8", program="e8One4"),
                         firmRules=dict(overallMode="trailing"))
