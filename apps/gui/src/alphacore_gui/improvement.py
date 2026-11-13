"""Loopback workbench operations over one operator-registered Hebe run."""

from pathlib import Path


class ImprovementError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


class Improvement:
    def __init__(self, root: Path, run_id: str):
        from alphahebe.improvement_service import api

        if api.IMPROVEMENT_SERVICE_API_VERSION != 1:
            raise ValueError("Improve requires Hebe improvement service API version 1.")
        root = root.expanduser().resolve(strict=True)
        if not (root / "run.sqlite3").is_file():
            raise ValueError("Improve requires an existing Hebe run repository.")
        self.repository = api.RunRepository(root)
        self.history = api.RunHistory(self.repository)
        self.repository.get_run(run_id)
        self.run_id = run_id

    def inspect(self):
        try:
            view = self.history.inspect(self.run_id)
        except RuntimeError as error:
            raise ImprovementError(
                "history_unavailable", "Hebe history cannot be read.", 409
            ) from error
        # Expose only the fields needed by the clients. Never expose run
        # manifests, evidence, payload files, or evaluation access tokens.
        return {
            "run": {"run_id": self.run_id},
            "baseline_version_id": view["baseline_version_id"],
            "current_version_id": view["current_version_id"],
            "versions": [
                {"version": {"version_id": row["version"]["version_id"]}}
                for row in view["versions"]
            ],
            "promotions": [
                {key: row[key] for key in ("outcome", "reason") if key in row}
                for row in view["promotions"]
            ],
            "selections": [
                {
                    key: row[key]
                    for key in (
                        "selection_id",
                        "sequence",
                        "status",
                        "selected_version_id",
                        "previous_version_id",
                        "reason",
                    )
                }
                for row in view["selections"]
            ],
        }

    def select(self, body):
        if not isinstance(body, dict) or set(body) != {
            "version_id",
            "expected_version_id",
            "reason",
            "idempotency_key",
        }:
            raise ImprovementError(
                "invalid_selection", "Specify a version, expected version, reason and request key."
            )
        if any(
            not isinstance(body[key], str) or not body[key].strip()
            for key in ("version_id", "reason", "idempotency_key")
        ) or (
            body["expected_version_id"] is not None
            and (
                not isinstance(body["expected_version_id"], str)
                or not body["expected_version_id"].strip()
            )
        ):
            raise ImprovementError(
                "invalid_selection", "Selection fields must be non-empty strings."
            )
        try:
            return self.repository.record_selection(
                run_id=self.run_id,
                selected_version_id=body["version_id"],
                expected_previous_version_id=body["expected_version_id"],
                reason=body["reason"],
                idempotency_key=body["idempotency_key"],
                metadata={"kind": "manual-artifact-choice"},
            )
        except RuntimeError as error:
            raise ImprovementError("selection_rejected", str(error), 409) from error
