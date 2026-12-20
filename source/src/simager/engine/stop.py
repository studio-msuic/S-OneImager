"""Stop signals: the whole job (cancel) or only the verification after the image is final (verify_cancel)."""


class Either:
    def __init__(self, *events):
        self.events = [e for e in events if e is not None]

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)
