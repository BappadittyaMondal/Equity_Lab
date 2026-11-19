# -*- coding: utf-8 -*-
"""Unit tests for Pending Upgrade Suggestions Auto-Archiving (Pending Upgrade/)."""

import pytest
from pathlib import Path
from datetime import datetime, timezone, timedelta

from app.services.research.report_archiver import (
    PENDING_UPGRADE_ROOT_DIR_NAME,
    PENDING_UPGRADE_CATEGORIES,
    ensure_pending_upgrade_directories,
    save_pending_upgrade_suggestion,
    quarantine_unnecessary_files,
)

IST = timezone(timedelta(hours=5, minutes=30))


class TestPendingUpgradeArchiver:
    """Test suite for Pending Upgrade auto-archiving functionality."""

    def test_ensure_pending_upgrade_directories(self, tmp_path: Path):
        """Verify all 3 category subfolders and gitkeep files are created."""
        upg_root = ensure_pending_upgrade_directories(base_root=tmp_path)
        assert upg_root.is_dir()
        assert upg_root.name == PENDING_UPGRADE_ROOT_DIR_NAME

        for cat in ("urgent-upgrade", "upgrade", "optional-upgrade"):
            cat_dir = upg_root / cat
            assert cat_dir.is_dir(), f"Missing category subfolder: {cat}"
            assert (cat_dir / ".gitkeep").exists()

    def test_save_urgent_upgrade_suggestion(self, tmp_path: Path):
        """Verify urgent upgrade suggestion saves into urgent-upgrade/."""
        fixed_ts = datetime(2026, 11, 14, 10, 30, tzinfo=IST)
        content = "# Urgent Fix: Zero Division Guard\nDetails here."
        p = save_pending_upgrade_suggestion(
            title="Zero Division In Reverse DCF",
            content=content,
            category="urgent-upgrade",
            timestamp=fixed_ts,
            base_root=tmp_path,
        )
        assert p.exists()
        assert p.parent.name == "urgent-upgrade"
        assert p.name == "ZERO_DIVISION_IN_REVERSE_DCF_2026-11-14_1030_IST.md"
        assert p.read_text(encoding="utf-8") == content

    def test_save_standard_upgrade_suggestion(self, tmp_path: Path):
        """Verify normal upgrade suggestion saves into upgrade/."""
        fixed_ts = datetime(2026, 11, 14, 11, 45, tzinfo=IST)
        content = "# Feature Upgrade: Self-Learning Bayesian Prior\nDetails here."
        p = save_pending_upgrade_suggestion(
            title="Dynamic Memory Prior Boost",
            content=content,
            category="upgrade",
            timestamp=fixed_ts,
            base_root=tmp_path,
        )
        assert p.exists()
        assert p.parent.name == "upgrade"
        assert p.name == "DYNAMIC_MEMORY_PRIOR_BOOST_2026-11-14_1145_IST.md"

    def test_save_optional_upgrade_suggestion(self, tmp_path: Path):
        """Verify optional upgrade suggestion saves into optional-upgrade/."""
        fixed_ts = datetime(2026, 11, 14, 12, 15, tzinfo=IST)
        content = "# Optional Feature: Credit Card Fine Print Scraper\nDetails here."
        p = save_pending_upgrade_suggestion(
            title="Automated Insurer Policy Scraper",
            content=content,
            category="optional-upgrade",
            timestamp=fixed_ts,
            base_root=tmp_path,
        )
        assert p.exists()
        assert p.parent.name == "optional-upgrade"
        assert p.name == "AUTOMATED_INSURER_POLICY_SCRAPER_2026-11-14_1215_IST.md"

    def test_pending_upgrade_not_quarantined(self, tmp_path: Path):
        """Verify quarantine_unnecessary_files ignores Pending Upgrade and does not quarantine it."""
        upg_root = ensure_pending_upgrade_directories(base_root=tmp_path)
        test_file = upg_root / "upgrade" / "TEST_UPGRADE.md"
        test_file.write_text("# Test", encoding="utf-8")

        moved = quarantine_unnecessary_files(base_root=tmp_path)
        assert test_file.exists()
        assert upg_root.exists()
        assert all("Pending Upgrade" not in str(m) for m in moved)
