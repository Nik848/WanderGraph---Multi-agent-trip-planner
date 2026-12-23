"""Unit tests for travel_dates and travelers constraint extraction & propagation."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage

from evaluation.mocks import load_backend_with_memory_checkpointer


class TestTravelDatesAndTravelers(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.backend = load_backend_with_memory_checkpointer()

    def test_empty_constraints_includes_travel_dates_and_travelers(self) -> None:
        constraints = self.backend._empty_constraints()
        self.assertIn("travel_dates", constraints)
        self.assertIn("travelers", constraints)
        self.assertEqual(constraints["travel_dates"], "")
        self.assertEqual(constraints["travelers"], "")

    def test_apply_default_constraints_preserves_fields_and_legacy_dates(self) -> None:
        merged = self.backend._apply_default_constraints(
            {
                "destination": "Singapore",
                "travel_dates": "2027-01-15 to 2027-01-20",
                "travelers": 2,
            }
        )
        self.assertEqual(merged["travel_dates"], "2027-01-15 to 2027-01-20")
        self.assertEqual(merged["travelers"], "2")
        self.assertEqual(merged["origin"], self.backend.DEFAULT_ORIGIN)
        self.assertEqual(merged["currency"], self.backend.DEFAULT_CURRENCY)

        legacy = self.backend._apply_default_constraints({"dates": "2027-04-10 to 2027-04-15"})
        self.assertEqual(legacy["travel_dates"], "2027-04-10 to 2027-04-15")
        self.assertNotIn("dates", legacy)

    def test_supervisor_prompt_and_extraction_initial_and_revision(self) -> None:
        captured_prompts: list[str] = []

        class _FakeLLM:
            def __init__(self) -> None:
                self.calls = 0

            def invoke(self, messages):
                user_text = str(messages[-1].content)
                captured_prompts.append(user_text)
                self.calls += 1
                if self.calls == 1:
                    return AIMessage(content=json.dumps({"allowed": True, "reason": ""}))
                if self.calls == 2:
                    return AIMessage(
                        content=json.dumps(
                            {
                                "selected_agents": [
                                    "flight_agent",
                                    "hotel_agent",
                                    "weather_agent",
                                    "budget_agent",
                                    "itinerary_agent",
                                ],
                                "trip_constraints": {
                                    "destination": "Singapore",
                                    "origin": "Delhi, India (DEL)",
                                    "travel_dates": "2027-01-15 to 2027-01-20",
                                    "duration": "5 days",
                                    "travelers": "2",
                                    "budget": "1.5 lakhs",
                                    "currency": "INR (₹)",
                                    "travel_style": "mid-range",
                                    "special_preferences": [],
                                },
                                "reasoning": "Full trip requested.",
                            }
                        )
                    )
                # Revision call: update travel_dates and travelers, preserve rest
                return AIMessage(
                    content=json.dumps(
                        {
                            "selected_agents": ["flight_agent", "hotel_agent", "weather_agent", "budget_agent", "itinerary_agent"],
                            "trip_constraints": {
                                "travel_dates": "2027-02-01 to 2027-02-06",
                                "travelers": "4",
                            },
                            "reasoning": "Updated dates and traveler count.",
                        }
                    )
                )

        fake_llm = _FakeLLM()
        with patch.object(self.backend, "llm", fake_llm):
            initial_out = self.backend.supervisor_agent(
                {
                    "user_query": "Plan a 5 days Singapore trip for 2 travelers from 2027-01-15 to 2027-01-20",
                    "re_run_mode": False,
                    "llm_calls": 0,
                }
            )
            self.assertIn("travel_dates", captured_prompts[1])
            self.assertIn("travelers", captured_prompts[1])
            self.assertEqual(initial_out["trip_constraints"]["travel_dates"], "2027-01-15 to 2027-01-20")
            self.assertEqual(initial_out["trip_constraints"]["travelers"], "2")

            revised_out = self.backend.supervisor_agent(
                {
                    "user_query": "Plan a 5 days Singapore trip for 2 travelers from 2027-01-15 to 2027-01-20",
                    "re_run_mode": True,
                    "revision_count": 1,
                    "human_feedback": "Move dates to 2027-02-01 to 2027-02-06 for 4 travelers.",
                    "trip_constraints": initial_out["trip_constraints"],
                    "selected_agents": initial_out["selected_agents"],
                    "llm_calls": initial_out["llm_calls"],
                }
            )
            self.assertEqual(revised_out["trip_constraints"]["travel_dates"], "2027-02-01 to 2027-02-06")
            self.assertEqual(revised_out["trip_constraints"]["travelers"], "4")
            self.assertEqual(revised_out["trip_constraints"]["destination"], "Singapore")
            self.assertEqual(revised_out["trip_constraints"]["budget"], "1.5 lakhs")

    def test_specialist_agents_receive_travel_dates_and_travelers(self) -> None:
        recorded_llm_prompts: dict[str, str] = {}
        recorded_queries: dict[str, str] = {}

        def _make_fake_llm(tag: str):
            class _SpyLLM:
                def invoke(self, messages):
                    recorded_llm_prompts[tag] = "\n".join(str(m.content) for m in messages)
                    return AIMessage(content=f"ok-{tag}", response_metadata={"finish_reason": "stop"})

            return _SpyLLM()

        async def _mock_aviation(tool_name: str, tool_args=None):
            return [{"type": "text", "text": json.dumps({"ok": True})}]

        async def _mock_tavily(query: str):
            recorded_queries["hotel"] = query
            return "1. **Test Hotel**"

        async def _mock_weather(city: str):
            return json.dumps({"city": city, "temp_c": 26})

        async def _mock_forecast(city: str):
            return json.dumps({"city": city, "forecast": []})

        base_state = {
            "user_query": "Plan a 5 days trip to Singapore",
            "trip_constraints": {
                "destination": "Singapore",
                "origin": "Delhi, India (DEL)",
                "travel_dates": "2027-03-10 to 2027-03-15",
                "duration": "5 days",
                "travelers": "3",
                "budget": "1.8 lakhs",
                "currency": "INR (₹)",
                "travel_style": "mid-range",
                "special_preferences": [],
            },
            "flight_results": "sample flights",
            "hotel_results": "sample hotels",
            "weather_results": "sample weather",
            "budget_results": "sample budget",
            "itinerary": "sample itinerary",
            "approved": True,
            "llm_calls": 0,
        }

        # Flight agent
        with (
            patch.object(self.backend, "llm", _make_fake_llm("flight")),
            patch.object(self.backend, "aviation_mcp_call", _mock_aviation),
        ):
            self.backend.flight_agent(base_state)
        self.assertIn("2027-03-10 to 2027-03-15", recorded_llm_prompts["flight"])
        self.assertIn("Travelers: 3", recorded_llm_prompts["flight"])

        # Hotel agent
        with patch.object(self.backend, "tavily_mcp_search", _mock_tavily):
            self.backend.hotel_agent(base_state)
        self.assertIn("2027-03-10 to 2027-03-15", recorded_queries["hotel"])
        self.assertIn("3 guests", recorded_queries["hotel"])

        # Weather agent
        with (
            patch.object(self.backend, "weather_mcp_search", _mock_weather),
            patch.object(self.backend, "forecast_mcp_search", _mock_forecast),
        ):
            w_out = self.backend.weather_agent(base_state)
        self.assertIn("2027-03-10 to 2027-03-15", w_out["weather_results"])

        # Budget agent
        with patch.object(self.backend, "llm", _make_fake_llm("budget")):
            self.backend.budget_agent(base_state)
        self.assertIn("2027-03-10 to 2027-03-15", recorded_llm_prompts["budget"])
        self.assertIn("Travelers: 3", recorded_llm_prompts["budget"])

        # Itinerary agent
        with patch.object(self.backend, "llm", _make_fake_llm("itinerary")):
            self.backend.itinerary_agent(base_state)
        self.assertIn("2027-03-10 to 2027-03-15", recorded_llm_prompts["itinerary"])
        self.assertIn("Travelers: 3", recorded_llm_prompts["itinerary"])

        # Final agent
        with patch.object(self.backend, "llm", _make_fake_llm("final")):
            self.backend.final_agent(base_state)
        self.assertIn("2027-03-10 to 2027-03-15", recorded_llm_prompts["final"])
        self.assertIn("Travelers: 3", recorded_llm_prompts["final"])


if __name__ == "__main__":
    unittest.main()
