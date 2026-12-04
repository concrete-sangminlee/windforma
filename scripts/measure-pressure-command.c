#define _GNU_SOURCE
#include <errno.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

int main(int argc, char **argv) {
    cpu_set_t cpus;
    struct timespec start, end;
    struct rusage usage;
    int status;

    if (argc < 3 || sched_getaffinity(0, sizeof(cpus), &cpus) < 0) return 1;
    int cpu = 0;
    while (cpu < CPU_SETSIZE && !CPU_ISSET(cpu, &cpus)) cpu++;
    if (cpu == CPU_SETSIZE) return 1;
    CPU_ZERO(&cpus);
    CPU_SET(cpu, &cpus);
    if (sched_setaffinity(0, sizeof(cpus), &cpus) < 0 || clock_gettime(CLOCK_MONOTONIC, &start) < 0) return 1;
    pid_t child = fork();
    if (child < 0) return 1;
    if (child == 0) {
        execvp(argv[2], argv + 2);
        perror(argv[2]);
        _exit(127);
    }
    while (wait4(child, &status, 0, &usage) < 0) {
        if (errno != EINTR) return 1;
    }
    if (!WIFEXITED(status) || WEXITSTATUS(status) != 0) return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
    if (clock_gettime(CLOCK_MONOTONIC, &end) < 0) return 1;
    double seconds = end.tv_sec - start.tv_sec + (end.tv_nsec - start.tv_nsec) / 1e9;
    FILE *out = fopen(argv[1], "w");
    if (!out) return 1;
    fprintf(out, "{\"wall_s\":%.9f,\"peak_rss_kib\":%ld,\"cpu\":%d}\n", seconds, usage.ru_maxrss, cpu);
    return fclose(out) != 0;
}
