# Things Yuna understands instantly, without a model

These are recognised on this computer, in a few milliseconds, before any model is asked, so they work with no internet and
no local model loaded. Anything else (a longer request, two things in one sentence, something unusual) goes to the planner,
which needs Gemini or a local model. Say them in English, or mixed with Nepali where the table shows it.

Each phrase below is checked by `services/agent/tests/test_docs_commands.py`: if one stops routing to the tool named beside
it, the test fails, so this page cannot drift from what she does.

| Say | Tool | What happens |
|---|---|---|
| `play Blinding Lights by The Weeknd` | `play_music` | Finds it in Spotify, plays the exact song, and says so only when Windows' media session confirms it |
| `next song` | `media_control` | Next track (also: previous, pause the music, resume the music) |
| `pause the music` | `media_control` | Pauses whatever Windows says is playing |
| `volume 50` | `set_volume` | Sets the volume to 50 (also: max volume, half volume, volume at 20) |
| `turn the sound off` | `set_volume` | Mutes (also: mute, sound off; and turn the sound on, unmute) |
| `louder` | `set_volume` | One step up (also: quieter, much louder, too loud, I can't hear you) |
| `volume up by 10` | `set_volume` | Moves by exactly the amount you said |
| `open Spotify` | `open_app` | Opens or brings forward an installed app. Uninstallers, repair and reset tools are never opened by a spoken name |
| `switch to Chrome` | `switch_window` | Brings that window forward (also: bring up chrome, focus word) |
| `alt tab` | `switch_window` | The previous window (also: next window, switch windows) |
| `close Notepad` | `close_window` | Closes it as its X button does; an app with unsaved work still asks, and that answer is yours |
| `find my resume` | `find_files` | Looks in your folders, newest first (also: where's my tax return, find a folder called invoices) |
| `find the latest pdf` | `find_files` | By kind: pdf, spreadsheet, slides, photos, videos, songs. Then say "open it" |
| `what time is it` | `get_time` | From this computer's clock, in your time zone (also: अहिले कति बज्यो) |
| `what's the date` | `get_time` | Also: what day is it |
| `what's the weather in Pokhara` | `get_weather` | Needs internet; says so plainly when it is offline |
| `take a screenshot` | `take_screenshot` | Saves it; nothing is sent anywhere |
| `set a timer for 5 minutes` | `set_timer` | Counts down and tells you |
| `remind me to stretch in 10 minutes` | `set_reminder` | Saved on this computer, with a spoken and on-screen alert |
| `hide Yuna` | `hide_yuna` | Hides the capsule. She keeps listening for the wake phrase |
| `copy` | `shortcut` | Also: paste, undo, redo, select all, save |
| `turn on the magnifier` | `magnifier` | Windows Magnifier, checked after the change |
| `magnify this` | `zoom` | Yuna's glass lens, following the mouse. `stop zooming` closes it |
| `place the zoom` | `zoom` | Numbered sections: say `section 1` to `section 6`, or `middle` |
| `magnify the search box` | `zoom` | Finds it in the window you're in and enlarges it |
| `read this page` | `read_page` | Reads the page in front of you aloud |
| `scroll down` | `scroll_page` | Also: scroll up, go to the bottom |
| `open the downloads folder` | `open_folder` | Also: documents, desktop, pictures |
| `minimize this` | `window_state` | Also: maximize, restore |
| `what's on my clipboard` | `read_clipboard` | Reads it back to you |
| `list my reminders` | `list_reminders` | |
| `find pricing on this page` | `find_on_page` | Highlights it on the page |
| `show me where the search box is` | `point_at` | |
| `where is the send button` | `point_at` | |
| `draw a star` | `draw` | |
| `explain how rain works with a drawing` | `draw` | |
| `close the board` | `close_board` | |
| `send hi to Mom on WhatsApp` | `send_message` | |
| `message Ram saying I'm late` | `send_message` | |
| `open my Instagram chats` | `open_chats` | |
| `log me out of Instagram` | `sign_out` | |
| `post hi on LinkedIn` | `publish_post` | |
| `write a LinkedIn post about my new job` | `write_post` | |
| `improve the post` | `improve_post` | |
| `post it` | `publish_post` | |
| `take a photo with the camera` | `camera_photo` | |
| `open the camera` | `camera` | |
| `take a photo` | `camera` | |
| `set a timer for 10 minutes` | `set_timer` | |
| `show the widget` | `widget` | |
| `turn off file access` | `change_setting` | |
| `section 2` | `zoom` | |
| `research solar panels` | `research` | |
| `what are you researching` | `research_status` | |
| `write a PDF about healthy sleep` | `write_document` | |
| `write a document about bees` | `write_document` | |
| `show me a 3D model of a rocket` | `draw` | |
| `draw a 3D cube` | `draw` | |
| `turn off captions by the mouse` | `change_setting` | |

Two commands joined by "and" ("open Chrome and play some jazz") are deliberately **not** in this list: they go to the planner
so each part is done in order and checked, instead of one half being done and the other swallowed.
