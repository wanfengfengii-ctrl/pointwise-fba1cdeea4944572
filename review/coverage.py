from dataclasses import dataclass

from issue.dispatch import LANES


@dataclass(frozen=True)
class LaneCoverage:
    answered: tuple[str, ...]
    unanswered: tuple[str, ...]


@dataclass(frozen=True)
class CoverageDirectory:
    lanes: dict[str, LaneCoverage]
    round_unanswered: tuple[str, ...]


def calculate_coverage(questions, closes):
    roster = tuple(question.question_id for question in questions)
    answered_anywhere = set()
    directories = {}
    for lane in LANES:
        answered = {
            question_id
            for first in closes[lane].result.receipts
            for question_id in first.question_ids
        }
        answered_anywhere.update(answered)
        directories[lane] = LaneCoverage(
            answered=tuple(question_id for question_id in roster if question_id in answered),
            unanswered=tuple(question_id for question_id in roster if question_id not in answered),
        )
    return CoverageDirectory(
        lanes=directories,
        round_unanswered=tuple(question_id for question_id in roster if question_id not in answered_anywhere),
    )
