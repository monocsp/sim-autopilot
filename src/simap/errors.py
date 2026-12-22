class SimapError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 오류."""


class NotFound(SimapError):
    pass


class Ambiguous(SimapError):
    pass


class StepFailed(SimapError):
    def __init__(self, index: int, label: str, cause: str):
        super().__init__(f"{index + 1}번 스텝 '{label}' 실패: {cause}")
        self.index = index
        self.label = label
        self.cause = cause


class Cancelled(SimapError):
    pass
