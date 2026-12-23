/* Starts the reporting program under the account it is installed for. */
#include <stdio.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    static char *const environment[] = { "PATH=/usr/bin:/bin", "LANG=C.UTF-8", NULL };

    (void)argc;
    execve(PROGRAM, argv, environment);
    perror(PROGRAM);
    return 126;
}
