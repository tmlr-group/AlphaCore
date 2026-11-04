"""Load only the public service selected by the workbench application."""

from alphacore_gui._provider_import import load_relocated


def load_apollo():
    try:
        provider = load_relocated("alphaapollo.task_service.api", "alphaapollo.workbench.api")
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "The workbench requires a compatible Apollo service installation. "
            "Install the Apollo wheel from your validated system combination. "
            f"Missing module: {error.name}."
        ) from error
    if getattr(provider, "WORKBENCH_API_VERSION", None) != 1:
        raise RuntimeError("The workbench requires Apollo workbench API version 1.")
    for name in (
        "TaskService",
        "RequestError",
        "application_directory",
        "read_resource",
        "mutate_resource",
        "validate_mutation_route",
    ):
        if not callable(getattr(provider, name, None)):
            raise RuntimeError(f"The Apollo workbench API is missing {name}.")
    return provider
