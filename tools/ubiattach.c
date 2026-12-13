#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

struct ubi_attach_req {
    int32_t ubi_num;
    int32_t mtd_num;
    int32_t vid_hdr_offset;
    int16_t max_beb_per1024;
    int8_t padding[10];
};
#define UBI_CTRL_IOC_MAGIC 'o'
#define UBI_IOCATT _IOW(UBI_CTRL_IOC_MAGIC, 64, struct ubi_attach_req)
#define UBI_IOCDET _IOW(UBI_CTRL_IOC_MAGIC, 65, int32_t)

int main(int argc, char **argv) {
    int fd = open("/dev/ubi_ctrl", O_RDWR);
    if (fd < 0) { perror("open /dev/ubi_ctrl"); return 1; }
    if (argc >= 3 && strcmp(argv[1], "-d") == 0) {
        int32_t ubi_num = atoi(argv[2]);
        if (ioctl(fd, UBI_IOCDET, &ubi_num) < 0) { perror("UBI_IOCDET"); return 1; }
        printf("Detached ubi%d\n", ubi_num);
        return 0;
    }
    if (argc < 2) {
        fprintf(stderr, "Usage: %s <mtd_num> [ubi_num] | %s -d <ubi_num>\n", argv[0], argv[0]);
        return 1;
    }
    struct ubi_attach_req req;
    memset(&req, 0, sizeof(req));
    req.mtd_num = atoi(argv[1]);
    req.ubi_num = (argc >= 3) ? atoi(argv[2]) : -1;
    int rc = ioctl(fd, UBI_IOCATT, &req);
    if (rc < 0) { perror("UBI_IOCATT"); return 1; }
    printf("Attached mtd%d -> ubi%d\n", req.mtd_num, rc);
    return 0;
}
