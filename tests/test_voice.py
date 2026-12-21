import unittest

from dictation import Commands, Dictation, TalkButton, punctuate
from tests.fakes import FakeTextPrompt


class DictationTest(unittest.TestCase):
    """What ends up in Claude Code's prompt as phrases are spoken."""

    def setUp(self):
        self.prompt = FakeTextPrompt()
        self.d = Dictation(self.prompt)

    def say(self, *phrases):
        for p in phrases:
            self.d.phrases.append(p)
        self.d.render()

    def test_live_partials_are_corrected_in_place(self):
        self.d.render("Add a doc")
        self.d.render("Add a dark mode")
        self.assertEqual(self.prompt.text, "Add a dark mode")
        self.say("Add a dark mode toggle")
        self.assertEqual(self.prompt.text, "Add a dark mode toggle")

    def test_phrases_become_sentences(self):
        self.say("Add a dark mode toggle", "Use blue, please", "and green.")
        self.assertEqual(self.prompt.text, "Add a dark mode toggle. Use blue, please and green.")

    def test_scratch_removes_the_last_phrase_from_the_prompt(self):
        self.say("Use purple", "Use blue")
        self.d.scratch()
        self.assertEqual(self.prompt.text, "Use purple")

    def test_submit_sends_the_prompt(self):
        self.say("Run the tests")
        self.assertTrue(self.d.submit())
        self.assertEqual((self.prompt.sent, self.prompt.text, self.d.shown), (["Run the tests"], "", ""))

    def test_nothing_is_typed_while_another_app_is_in_front(self):
        self.prompt.front = False
        self.say("Run the tests")
        self.assertFalse(self.d.submit())
        self.assertEqual(self.prompt.text, "")
        self.prompt.front = True
        self.d.render("and fix")
        self.assertEqual(self.prompt.text, "Run the tests and fix")

    def test_clear_deletes_only_what_was_dictated(self):
        self.prompt.text = "typed by hand: "
        self.say("Run the tests")
        self.d.clear()
        self.assertEqual(self.prompt.text, "typed by hand: ")


class PunctuateTest(unittest.TestCase):
    """Spoken punctuation, as the speech model writes it, becomes the character."""

    def test_closers_attach_to_the_word_before(self):
        self.assertEqual(punctuate("Does it pass, question mark."), "Does it pass?")
        self.assertEqual(punctuate("Run the tests comma then lint period"), "Run the tests, then lint.")
        self.assertEqual(punctuate("Wow exclamation point"), "Wow!")

    def test_sentence_enders_capitalise_what_follows(self):
        self.assertEqual(punctuate("Fix it period then run the tests"), "Fix it. Then run the tests")

    def test_dashes_and_parentheses(self):
        for said in ("one m dash two", "one, em-dash, two", "one M-dash two", "one emdash two"):
            self.assertEqual(punctuate(said), "one—two", said)
        self.assertEqual(punctuate("the tests open paren all of them close paren pass"),
                         "the tests (all of them) pass")

    def test_only_whole_words(self):
        self.assertEqual(punctuate("Update the dashboard and the comma-separated list"),
                         "Update the dashboard and the comma-separated list")

    def test_a_phrase_of_its_own_joins_the_one_before(self):
        prompt = FakeTextPrompt()
        d = Dictation(prompt)
        d.phrases += ["Run the tests", "Question mark.", "and then lint"]
        d.render("m dash")
        self.assertEqual(prompt.text, "Run the tests? And then lint—")


class TalkButtonTest(unittest.TestCase):
    def setUp(self):
        self.b = TalkButton()

    def test_hold_to_talk(self):
        self.assertEqual(self.b.press(listening=False, now=10), "listen")
        self.assertTrue(self.b.release(now=13))

    def test_tap_to_start_and_tap_to_stop(self):
        self.assertEqual(self.b.press(listening=False, now=10), "listen")
        self.assertFalse(self.b.release(now=10.2))  # keeps listening
        self.assertEqual(self.b.press(listening=True, now=20), "stop")
        self.assertFalse(self.b.release(now=21))


class CommandsTest(unittest.TestCase):
    def setUp(self):
        self.c = Commands("hey claude", "submit")

    def test_submit_word_ends_a_phrase(self):
        self.assertEqual(self.c.parse("Use blue as the accent color. Submit."), ("submit", "Use blue as the accent color."))
        self.assertEqual(self.c.parse("Submit"), ("submit", ""))
        self.assertEqual(self.c.parse("Submit the form, then check it"), ("text", "Submit the form, then check it"))

    def test_commands_only_count_on_their_own(self):
        self.assertEqual(self.c.parse("Cancel."), ("cancel", ""))
        self.assertEqual(self.c.parse("Scratch that!"), ("scratch", ""))
        self.assertEqual(self.c.parse("Cancel the job"), ("text", "Cancel the job"))

    def test_multi_word_submit_phrase(self):
        c = Commands("hey claude", "send it")
        self.assertEqual(c.parse("Run the tests, send it."), ("submit", "Run the tests"))

    def test_wake_phrase_and_how_the_model_spells_it(self):
        self.assertEqual(self.c.after_wake("Hey, Claude. Run the tests."), "Run the tests.")
        self.assertEqual(self.c.after_wake("hey cloud run the tests"), "run the tests")
        self.assertIsNone(self.c.after_wake("I think we should get lunch"))

    def test_wake_phrase_at_the_start_only(self):
        self.assertEqual(self.c.after_wake("So, hey Claude, look", anywhere=True), "look")
        self.assertIsNone(self.c.after_wake("So, hey Claude, look", anywhere=False))
        self.assertEqual(self.c.after_wake("Hey Claude, look", anywhere=False), "look")
