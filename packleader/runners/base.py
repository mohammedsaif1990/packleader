"""Runner interface (B2)."""

from __future__ import annotations

import abc
import os
import subprocess


class Runner(abc.ABC):
    @abc.abstractmethod
    def run_script(
        self, text: str, cwd=None, timeout_s=None
    ) -> tuple[int, str]:
        raise NotImplementedError

    @abc.abstractmethod
    def start_job(self, argv, cwd=None, tag="job") -> str:
        raise NotImplementedError

    @abc.abstractmethod
    def job_state(self, job_id: str):
        raise NotImplementedError

    @abc.abstractmethod
    def stop_job(self, job_id: str) -> bool:
        raise NotImplementedError
