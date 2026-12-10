"""Personal cloud synchronization powered by rclone."""

__version__ = "0.1.3"

try:
    from ._build_info import BUILD_TIMESTAMP
except ModuleNotFoundError as error:
    if error.name != f"{__name__}._build_info":
        raise
    BUILD_TIMESTAMP = None


def version_description():
    if BUILD_TIMESTAMP is None:
        return f"{__version__} (source checkout)"
    return f"{__version__} (built {BUILD_TIMESTAMP})"
