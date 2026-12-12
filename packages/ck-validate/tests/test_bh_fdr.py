"""Tests for O7 BH-FDR check."""
from ck_validate.checks.bh_fdr import bh_fdr_threshold, check_bh_fdr


def test_bh_fdr_empty():
    assert check_bh_fdr([]).status == "WARN"


def test_bh_fdr_all_significant():
    assert check_bh_fdr([0.001, 0.002, 0.003], n_significant_threshold=2).status == "PASS"


def test_bh_fdr_mostly_not_significant():
    assert check_bh_fdr([0.5, 0.6, 0.7, 0.8], n_significant_threshold=2).status == "FAIL"


def test_bh_fdr_threshold_mixed():
    threshold = bh_fdr_threshold([0.001, 0.01, 0.05, 0.5, 0.8], q=0.05)
    assert threshold == 0.01
