"""Load the versioned Diana evaluation service without private imports."""

from alphacore_gui._provider_import import load_relocated


def load_diana():
    try:
        provider = load_relocated("alphadiana.evaluation_service.api", "alphadiana.dashboard.api")
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "The evaluation dashboard requires a compatible Diana installation. "
            "Install the Diana wheel from your validated system combination. "
            f"Missing module: {error.name}."
        ) from error
    if getattr(provider, "DASHBOARD_API_VERSION", None) != 1:
        raise RuntimeError("The evaluation dashboard requires Diana dashboard API version 1.")
    for name in ("DashboardService", "DashboardError", "AnalysisJobs", "default_dashboard_paths"):
        if not callable(getattr(provider, name, None)):
            raise RuntimeError(f"The Diana dashboard API is missing {name}.")
    return provider
