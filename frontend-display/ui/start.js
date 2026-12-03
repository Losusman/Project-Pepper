/* Pepper - start-up: the first paint, then boot().
   ALWAYS THE LAST FILE index.html loads. Every screen's file declares its
   functions and initial state at load time; painting or talking to the API
   before all of them have loaded lets a fast reply run ahead of code it needs,
   or lets a later file's `state.x = null` wipe what start-up just loaded. A new
   screen's <script> goes ABOVE this one. tests/test_ui.py holds it in place. */

/* THE FIRST PAINT GOES LAST. This used to sit a thousand lines higher, ahead of
   31 top-level consts - money, fmtMoney, the greeting tables - so any render
   path that touched one hit its temporal dead zone and threw, killing the rest
   of the script on the way. The symptoms were odd and far away: clicking
   Dashboard left the Inbox on screen, Data migration showed the general ledger,
   because the crumb updated but the page HTML never got assigned. Painting
   after every declaration removes the whole class. */
render();

/* THEN START. boot() talks to the API; it starts only once every file has
   loaded, so a fast reply can never run ahead of code it needs. */
boot();
