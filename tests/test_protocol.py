import json

import pytest

from agentic_utopia.mame import protocol
from agentic_utopia.mame.protocol import Hello, InputEvent, Peek, ProtocolError, State


def test_action_is_flat_and_omits_unchanged_inputs():
    packet = protocol.action(l_disc="Up-Up-Right", r_press="Enter")
    assert packet == {"type": "action", "l_disc": "Up-Up-Right", "r_press": "Enter"}
    assert all(not isinstance(v, (dict, list)) for v in packet.values())


@pytest.mark.parametrize("kwargs", [{"l_disc": "North"}, {"r_press": "Up"}, {"l_press": "10"}])
def test_action_rejects_names_mame_does_not_have(kwargs):
    with pytest.raises(ValueError):
        protocol.action(**kwargs)


def test_encode_has_no_whitespace_for_the_lua_parser():
    line = protocol.encode(protocol.action(l_disc="NONE", r_disc="Left"))
    assert line.endswith(b"\n") and b" " not in line


def test_decode_state_parses_frame_stamped_events():
    line = json.dumps({"type": "state", "frame": 812, "raw": {"gold_l": 100},
                       "disc": {"L": "Right", "R": "NONE"},
                       "events": ["810 L Right 1", "811 R Lower-Left 0"]})
    state = protocol.decode(line)
    assert isinstance(state, State)
    assert state.frame == 812 and state.raw == {"gold_l": 100}
    assert state.events == [InputEvent(810, "L", "Right", True), InputEvent(811, "R", "Lower-Left", False)]


def test_peek_hex_is_four_digits_per_word():
    peek = protocol.decode(json.dumps({"type": "peek", "frame": 3, "base": 0x32F, "hex": "2a00beef"}))
    assert isinstance(peek, Peek)
    assert peek.as_dict() == {0x32F: 0x2A00, 0x330: 0xBEEF}


def test_peek_rejects_a_partial_word():
    with pytest.raises(ProtocolError):
        protocol.decode(json.dumps({"type": "peek", "base": 0, "hex": "abc"}))


def test_hello_reports_missing_inputs_per_side():
    every = sorted(protocol.ALL_INPUTS)
    hello = Hello(inputs={"L": every, "R": [n for n in every if n != "Enter"]})
    assert hello.missing_inputs() == {"R": ["Enter"]}


def test_unknown_packet_type_is_a_protocol_error():
    with pytest.raises(ProtocolError):
        protocol.decode('{"type": "nonsense"}')
