/* Mutual exclusion: two processes, one binary semaphore.
   Model parameters & bounds (HW5):
     - Processes: N = 2 (P1, P2)
     - Process states: 0 (idle), 1 (entering), 2 (critical), 3 (exiting)
     - Semaphore: bool sem (false = free, true = locked)
     - State space: bounded; acquisition and release are atomic.

   Safety and liveness properties in LTL.
*/

bool sem = false;
byte p1_state = 0;
byte p2_state = 0;

active proctype P1() {
    do
    :: p1_state == 0 -> p1_state = 1
    :: atomic { p1_state == 1 && sem == false ->
                sem = true; p1_state = 2 }
    :: p1_state == 2 -> p1_state = 3
    :: atomic { p1_state == 3 ->
                sem = false; p1_state = 0 }
    od
}

active proctype P2() {
    do
    :: p2_state == 0 -> p2_state = 1
    :: atomic { p2_state == 1 && sem == false ->
                sem = true; p2_state = 2 }
    :: p2_state == 2 -> p2_state = 3
    :: atomic { p2_state == 3 ->
                sem = false; p2_state = 0 }
    od
}

/* LTL properties */

ltl mutex { [] !(p1_state == 2 && p2_state == 2) }

ltl sem_safety {
    [] ((!sem && X sem) -> X (p1_state == 2 || p2_state == 2))
}

ltl exit_safety {
    [] ((p1_state == 2) -> X (p1_state == 2 || p1_state == 3))
}

ltl live_p1 {
    [] (p1_state == 1 -> <> (p1_state == 2))
}

ltl live_p2 {
    [] (p2_state == 1 -> <> (p2_state == 2))
}