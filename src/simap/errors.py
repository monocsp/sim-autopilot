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


class TimedOut(SimapError):
    """기다렸지만 요소나 조건이 끝내 맞지 않았다. missing은 '없어서'인지(모호해서가 아니라)를 뜻한다."""

    def __init__(self, message: str, *, missing: bool):
        super().__init__(message)
        self.missing = missing


class Finished(SimapError):
    """끝내기 스텝이 성공해 루프를 여기서 끝낸다. mode는 done(완료)이나 stop(중단)."""

    def __init__(self, index: int, label: str, mode: str):
        word = "완료" if mode == "done" else "중단"
        super().__init__(f"{index + 1}번 스텝 '{label}' 성공으로 {word}")
        self.index = index
        self.label = label
        self.mode = mode
