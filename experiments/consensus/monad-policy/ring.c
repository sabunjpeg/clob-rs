#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/syscall.h>
#include <linux/io_uring.h>
int main(void) {
    struct io_uring_params params = {0};
    int fd = (int)syscall(__NR_io_uring_setup, 2, &params);
    if(fd < 0) { printf("io_uring_setup(entries=2,flags=0) errno=%d %s\n",errno,strerror(errno)); return 1; }
    puts("created an empty io_uring");
    close(fd);
    return 0;
}
