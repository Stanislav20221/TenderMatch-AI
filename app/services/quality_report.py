import json
from pathlib import Path

from pydantic import ValidationError

from app.schemas.quality import SearchQualityReport

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REPORT_PATH = PROJECT_ROOT / "reports" / "search_quality_latest.json"
MAX_REPORT_BYTES = 10 * 1024 * 1024


class QualityReportMissing(Exception):
    """The fixed latest-report artifact does not exist."""


class QualityReportInvalid(Exception):
    """The report is unreadable, corrupt, or is not a completed evaluation."""


def read_report_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_latest_quality_report() -> SearchQualityReport:
    """Load and validate the one fixed report path. No database or API calls occur."""
    if REPORT_PATH.is_symlink():
        raise QualityReportInvalid("quality report path must not be a symlink")
    try:
        size = REPORT_PATH.stat().st_size
        if size > MAX_REPORT_BYTES:
            raise QualityReportInvalid("quality report exceeds the size limit")
        raw_text = read_report_text(REPORT_PATH)
    except FileNotFoundError as exc:
        raise QualityReportMissing from exc
    except OSError as exc:
        raise QualityReportInvalid("quality report cannot be read") from exc
    except UnicodeError as exc:
        raise QualityReportInvalid("quality report is not valid UTF-8") from exc

    try:
        payload = json.loads(raw_text)
        return SearchQualityReport.model_validate(payload)
    except (json.JSONDecodeError, UnicodeError, ValidationError, TypeError, ValueError, RecursionError) as exc:
        raise QualityReportInvalid("quality report is invalid or has not been evaluated") from exc
