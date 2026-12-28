/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include <sys/param.h>
#include <sys/systm.h>
#include <sys/proc.h>
#include <sys/vnode.h>
#include <sys/uio.h>
#include <sys/fcntl.h>
#include <sys/kauth.h>
#include <sys/conf.h>
#include <sys/stat.h>
#include <sys/errno.h>
#include <sys/msgbuf.h>
#include <IOKit/IOLib.h>
#include "WifiFirmware.h"

/* Set by the first overlay mount, after every Data addon file is installed. */
extern volatile int native_gpu_addon_stage;

/* Called on the wireless worker after the Data addon becomes available.
 * Successful ownership is transferred to its boot-lifetime firmware cache. */
int sheng_wifi_firmware_read(const char *name, uint8_t **data, size_t *size) {
  *data = NULL; *size = 0;
  /* join.txt: the unattended-test network file, present only when staged locally and read only with sheng-wifi-aj=1. */
  if (!name || (strcmp(name, "amss.bin") && strcmp(name, "amss2.bin") && strcmp(name, "amss20.bin") &&
                strcmp(name, "m3.bin") && strcmp(name, "board-2.bin") && strcmp(name, "board.bin") &&
                strcmp(name, "regdb.bin") && strcmp(name, "join.txt"))) return ENOENT;
  if (native_gpu_addon_stage < 1) return EAGAIN;
  char path[160]; snprintf(path, sizeof(path), "%s/%s", SHENG_WIFI_FIRMWARE_ROOT, name);
  vfs_context_t ctx = vfs_context_kernel(); vnode_t vp = NULL;
  int error = vnode_open(path, FREAD, 0, 0, &vp, ctx);
  uint8_t *buffer = NULL; size_t length = 0;
  if (!error) {
    struct vnode_attr va; VATTR_INIT(&va); VATTR_WANTED(&va, va_data_size);
    error = vnode_getattr(vp, &va, ctx);
    if (!error && (vnode_vtype(vp) != VREG || !va.va_data_size || va.va_data_size > 32u * 1024 * 1024)) error = EINVAL;
    if (!error) {
      length = (size_t)va.va_data_size; buffer = IOMallocData(length);
      if (!buffer) error = ENOMEM;
      else {
        int resid = 0;
        error = vn_rdwr(UIO_READ, vp, (caddr_t)buffer, (int)length, 0, UIO_SYSSPACE,
            IO_NOAUTH, vfs_context_ucred(ctx), &resid, vfs_context_proc(ctx));
        if (!error && resid) error = EIO;
      }
    }
  }
  if (vp) vnode_close(vp, FREAD, ctx);
  if (error) { if (buffer) IOFreeData(buffer, length); return error; }
  *data = buffer; *size = length; return 0;
}

/* ---- Read-only BSD raw character device reader for external USB-C SSD root (usb-root=1) ---- */

int muyu_usb_cdev_open(dev_t dev) {
  int maj = major(dev);
  if (maj < 0 || maj >= nchrdev || !cdevsw[maj].d_open || !cdevsw[maj].d_read)
    return ENXIO;
  return cdevsw[maj].d_open(dev, FREAD, S_IFCHR, kernproc);
}

int muyu_usb_cdev_read(dev_t dev, uint64_t byteOffset, uint32_t bytes, void *dst) {
  if (!dst || !bytes) return EINVAL;
  int maj = major(dev);
  if (maj < 0 || maj >= nchrdev || !cdevsw[maj].d_read)
    return ENXIO;
  uio_t uio = uio_create(1, (off_t)byteOffset, UIO_SYSSPACE, UIO_READ);
  if (!uio) return ENOMEM;
  int err = uio_addiov(uio, CAST_USER_ADDR_T(dst), (user_size_t)bytes);
  if (!err) {
    err = cdevsw[maj].d_read(dev, uio, 0);
    if (!err && uio_resid(uio) != 0)
      err = EIO;
  }
  uio_free(uio);
  return err;
}

int muyu_usb_cdev_open_rw(dev_t dev) {
  int maj = major(dev);
  if (maj < 0 || maj >= nchrdev || !cdevsw[maj].d_open || !cdevsw[maj].d_read || !cdevsw[maj].d_write)
    return ENXIO;
#ifdef O_SHLOCK
  int err = cdevsw[maj].d_open(dev, FREAD | FWRITE | O_SHLOCK, S_IFCHR, kernproc);
  if (err == 0)
    return 0;
#endif
  return cdevsw[maj].d_open(dev, FREAD | FWRITE, S_IFCHR, kernproc);
}

int muyu_usb_cdev_write(dev_t dev, uint64_t byteOffset, uint32_t bytes, const void *src) {
  if (!src || !bytes) return EINVAL;
  int maj = major(dev);
  if (maj < 0 || maj >= nchrdev || !cdevsw[maj].d_write)
    return ENXIO;
  uio_t uio = uio_create(1, (off_t)byteOffset, UIO_SYSSPACE, UIO_WRITE);
  if (!uio) return ENOMEM;
  int err = uio_addiov(uio, CAST_USER_ADDR_T(src), (user_size_t)bytes);
  if (!err) {
    err = cdevsw[maj].d_write(dev, uio, 0);
    if (!err && uio_resid(uio) != 0)
      err = EIO;
  }
  uio_free(uio);
  return err;
}

void muyu_usb_cdev_close(dev_t dev) {
  int maj = major(dev);
  if (maj >= 0 && maj < nchrdev && cdevsw[maj].d_close)
    (void)cdevsw[maj].d_close(dev, FREAD, S_IFCHR, kernproc);
}

uint32_t muyu_msgbuf_copy(uint32_t *cursor, int *inited, char *dst, uint32_t maxBytes) {
  struct msgbuf *m = msgbufp;
  if (!cursor || !inited || !dst || !maxBytes) return 0;
  if (!m || !m->msg_bufc || m->msg_size <= 1 || m->msg_magic != MSG_MAGIC) return 0;
  uint32_t size = (uint32_t)m->msg_size;
  int wx = m->msg_bufx;
  if (wx < 0 || (uint32_t)wx >= size) return 0;
  uint32_t write = (uint32_t)wx;
  uint32_t copied = 0;

  if (!*inited) {
    *inited = 1;
    uint32_t start = 0, avail = write;
    if (m->msg_bufc[write] != '\0') {
      start = write;
      avail = size;
    }
    if (avail > maxBytes) {
      start = (write + size - maxBytes) % size;
      avail = maxBytes;
    }
    if (avail) {
      uint32_t first = size - start;
      if (first > avail) first = avail;
      memcpy(dst, m->msg_bufc + start, first);
      if (avail > first) memcpy(dst + first, m->msg_bufc, avail - first);
      copied = avail;
    }
    *cursor = write;
    return copied;
  }

  uint32_t cur = *cursor;
  if (cur >= size) cur = write;
  if (cur == write) return 0;
  uint32_t avail = (write >= cur) ? (write - cur) : (size - cur + write);
  if (avail > maxBytes) {
    cur = (write + size - maxBytes) % size;
    avail = maxBytes;
  }
  uint32_t first = size - cur;
  if (first > avail) first = avail;
  memcpy(dst, m->msg_bufc + cur, first);
  if (avail > first) memcpy(dst + first, m->msg_bufc, avail - first);
  *cursor = write;
  return avail;
}
