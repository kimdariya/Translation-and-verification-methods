#ifndef MAX_DEPTH
#define MAX_DEPTH 3
#endif

#ifndef MAX_FRAMES
#define MAX_FRAMES 4
#endif

#define ADDR_MAIN 0
#define ADDR_F1   1
#define ADDR_F2   2

int sp = 0;            /* указатель вершины кадра (0..MAX_FRAMES) */
int depth = 0;         /* текущая глубина стека вызовов */
int ret_stack[MAX_FRAMES];
int pc = ADDR_MAIN;
bool overflow_err = false;
bool underflow_err = false;
bool returned_ok = false;

active proctype FrameMachine() {
    int steps = 0;
    int next_addr = ADDR_F1;
    do
    :: steps < 6 ->
        steps++;
        if
        :: (pc == ADDR_MAIN || pc == ADDR_F1) ->
            if
            :: (pc == ADDR_MAIN) -> next_addr = ADDR_F1;
            :: else -> next_addr = ADDR_F2;
            fi;
            /* Попытка push нового кадра */
            if
            :: (depth >= MAX_DEPTH || sp >= MAX_FRAMES) ->
                overflow_err = true;
                break;
            :: else ->
                ret_stack[sp] = next_addr;
                sp++;
                depth++;
                pc = next_addr;
            fi;
        :: else ->
            /* Возврат из текущего кадра */
            if
            :: (sp <= 0 || depth <= 0) ->
                underflow_err = true;
                break;
            :: else ->
                sp--;
                depth--;
                pc = ret_stack[sp];
                if
                :: (depth == 0 && pc == ADDR_F1) ->
                    returned_ok = true;
                :: else -> skip;
                fi;
            fi;
        fi;
    :: else -> break;
    od;
}

/* Safety 1: длина стека не превышает MaxDepth */
ltl stack_bound { [](depth <= MAX_DEPTH) }

/* Safety 2: нет выхода за границы массива кадров и отрицательного указателя */
ltl frame_bounds { [](sp >= 0 && sp <= MAX_FRAMES && !overflow_err && !underflow_err) }

/* Liveness: при корректных границах происходит возврат на корректный адрес */
ltl return_liveness { <>(returned_ok) }