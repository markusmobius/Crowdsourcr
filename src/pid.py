
import os
import logging
import fcntl
import errno
import signal

def check(path):
    # try to read the pid from the pidfile
    pid = None
    try:
        logging.info("Checking pidfile '%s'", path)
        with open(path) as f:
            pid = int(f.read().strip())
    except FileNotFoundError:
        pid = None

    # try to kill the process
    try:
        if pid is not None:
            logging.info("Killing PID %s", pid)
            os.kill(pid, signal.SIGKILL)
    except OSError as e:
        # re-raise if the error wasn't "No such process"
        if e.errno != errno.ESRCH:
            raise

def write(path):
    pidfile = None
    try:
        pid = os.getpid()
        pidfile = open(path, 'w')
        # get a non-blocking exclusive lock
        fcntl.flock(pidfile.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        # clear out the file
        pidfile.seek(0)
        pidfile.truncate(0)
        # write the pid
        pidfile.write(str(pid))
        logging.info("Writing PID %s to '%s'", pid, path)
    finally:
        if pidfile is not None:
            pidfile.close()

def remove(path):
    try:
        # make sure we delete our pidfile
        logging.info("Removing pidfile '%s'", path)
        os.unlink(path)
    except OSError:
        pass