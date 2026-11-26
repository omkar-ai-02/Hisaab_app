"""
Phase 7 Evaluation Suite — 30-50 labelled utterances.
Measures extraction accuracy and latency across all LLM backends.
Implemented in Phase 7.
"""

# Utterances are in tests/eval/utterances.jsonl
# Run: python tests/eval/run_eval.py
#
# Schema of each utterance:
# {
#   "id": "u001",
#   "language": "hi",
#   "text": "Aaj Sharma madam ke yahan 4 ghante kaam kiya, 500 rupaye mile",
#   "expected": {
#     "employer": "Sharma Madam",
#     "work_date": "today",
#     "hours": 4.0,
#     "amount_earned": 500.0,
#     "amount_paid": 500.0,
#     "amount_pending": 0.0
#   }
# }
