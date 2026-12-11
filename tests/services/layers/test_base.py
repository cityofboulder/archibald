"""Tests for BaseLayer, the 1.x name for Layer."""

from archibald.services import BaseLayer
from archibald.services.layer import Layer


def test_base_layer_is_layer_when_imported():
    assert BaseLayer is Layer
