#ifndef MAX_DEPTH
#define MAX_DEPTH 3
#endif

#ifndef MAX_FRAMES
#define MAX_FRAMES 4
#endif

#define ADDR_MAIN 0
#define ADDR_F1   1
#define ADDR_F2   2
#define ADDR_F1_RETURN 3
#define ADDR_DONE 4

int sp = 0;            /* указатель вершины кадра (0..MAX_FRAMES) */
int depth = 0;         /* текущая глубина стека вызовов */
int ret_stack[MAX_FRAMES];
int pc = ADDR_MAIN;
bool overflow_err = false;
bool underflow_err = false;
bool returned_ok = false;

active proctype FrameMachine() {
    do
    :: pc == ADDR_MAIN ->
        if
        :: (depth >= MAX_DEPTH || sp >= MAX_FRAMES) ->
            overflow_err = true;
            break;
        :: else ->
            ret_stack[sp] = ADDR_DONE;
            sp++;
            depth++;
            pc = ADDR_F1;
        fi;
    :: pc == ADDR_F1 ->
        if
        :: (depth >= MAX_DEPTH || sp >= MAX_FRAMES) ->
            overflow_err = true;
            break;
        :: else ->
            ret_stack[sp] = ADDR_F1_RETURN;
            sp++;
            depth++;
            pc = ADDR_F2;
        fi;
    :: pc == ADDR_F2 ->
        if
        :: (sp <= 0 || depth <= 0) ->
            underflow_err = true;
            break;
        :: else ->
            sp--;
            depth--;
            pc = ret_stack[sp];
        fi;
    :: pc == ADDR_F1_RETURN ->
        if
        :: (sp <= 0 || depth <= 0) ->
            underflow_err = true;
            break;
        :: else ->
            sp--;
            depth--;
            pc = ret_stack[sp];
        fi;
    :: pc == ADDR_DONE ->
        returned_ok = true;
        break;
    od;
}

/* Safety 1: длина стека не превышает MaxDepth */
ltl stack_bound { [](depth >= 0 && depth <= MAX_DEPTH && !overflow_err && !underflow_err) }

/* Safety 2: нет выхода за границы массива кадров и отрицательного указателя */
ltl frame_bounds { [](sp >= 0 && sp <= MAX_FRAMES && !overflow_err && !underflow_err) }

/* Liveness: при корректных границах происходит возврат на корректный адрес */
ltl return_liveness { <>(returned_ok) }