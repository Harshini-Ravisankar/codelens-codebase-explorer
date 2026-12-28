"""Core module in the sample dependency repository."""

from .utils import helper

import requests


def run() -> str:
    return helper()
