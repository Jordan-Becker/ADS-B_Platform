import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source" / "recording"))
"""Raw capture wire, streaming and reconnect regression checks without a live receiver."""
import queue
import socket
import struct
import threading
import time
import unittest
from radio import BeastFrames, Capture, HEADER, MAGIC, MINUTE_US, MLAT_TIMESTAMP, inspect_segment


def message(header=b'\x8d', stamp=bytes.fromhex('fe1a1a33331a'), signal=0x1a):
    return stamp + bytes([signal]) + header + bytes.fromhex('a01a1a313233ff841a33441100')


def wire(data, kind=b'3'):
    return b'\x1a' + kind + data.replace(b'\x1a',b'\x1a\x1a')


def recordings(raw):
    for i in range(HEADER.size,len(raw),25):
        yield (struct.unpack_from('>I',raw,i)[0],bytes(raw[i+4:i+25]))


class TestRadio(unittest.TestCase):
    def test_stream_fragmentation_and_resync(self):
        # Preserve duplicate frames and DF18 control fields; discard other frame types.
        p = message()
        wanted = [p,p]+[message(bytes([0x90|i])) for i in range(8)]
        noise = b'garbage\x1a3' + b'short' + wire(b'12345678\x1a',b'1') + wire(p,b'4') + wire(p,b'2')
        data = noise + wire(message(stamp=MLAT_TIMESTAMP)) + wire(message(header=b'\xa4')) + b''.join(wire(f) for f in wanted)
        for step in (1,2,8,21,22,23,50,len(data)):
            parser=BeastFrames()
            out=[]
            for i in range(0,len(data),step):
                out.extend(parser.feed(data[i:i+step]))
            self.assertEqual(out,wanted,step)

    def test_minute_clock_idle_flush_and_subminute_capacity(self):
        capture=Capture(segment_limit=60,queue_limit=1200)
        start=1796774400000000 // MINUTE_US * MINUTE_US
        stream=BeastFrames()
        for delta in (128,128,150,59_999_999,60_000_008):
            capture._consume(stream,wire(message()),start+delta)
        capture._consume(stream,b'',start+120_000_000)
        segments=capture.drain()
        self.assertEqual([t-start for t,_ in segments],[128,150,60_000_008])
        self.assertEqual([inspect_segment(t,r)[0] for t,r in segments],[2,2,1])
        self.assertEqual([o for t,r in segments for o,_ in recordings(r)],[128,128,150,59_999_999,8])
        self.assertTrue(all(body==message() for t,r in segments for _,body in recordings(r)))
        self.assertEqual(capture.status()['bufferDroppedMessages'],0)
        for t,r in segments:
            for bad in (r+b'?',bytearray(r[:15]),b'WRONGHDR'+r[8:]):
                with self.assertRaises(ValueError):inspect_segment(t,bad)
            with self.assertRaises(ValueError):inspect_segment(t+1,r)

    def test_queue_budget(self):
        capture=Capture(queue_limit=41)
        stream=BeastFrames()
        start=1796774400000000 // MINUTE_US * MINUTE_US
        capture._consume(stream,wire(message()),start)
        capture._consume(stream,wire(message()),start+MINUTE_US)
        capture._consume(stream,b'',start+2*MINUTE_US)
        self.assertEqual(len(capture.drain()),1)
        self.assertEqual(capture.status()['receivedMessages'],2)
        self.assertEqual(capture.status()['bufferDroppedMessages'],1)

    def test_socket_eof_and_reconnect(self):
        done=threading.Event()
        received=threading.Event()
        errors=queue.SimpleQueue()
        p,q=message(),message(header=b'\x91',signal=8)
        with socket.socket() as server:
            server.bind(('127.0.0.1',0));server.listen(2);server.settimeout(4)
            def serve():
                try:
                    conn,_=server.accept()
                    with conn:
                        conn.sendall(wire(p)+wire(q)[:8]) # Drop mid-frame.
                    conn,_=server.accept()
                    with conn:
                        conn.sendall(wire(q)*2);received.set();done.wait(3)
                except OSError as err: errors.put(err)
            worker=threading.Thread(target=serve)
            worker.start()
            capture=Capture(server.getsockname()[1],retry_s=.05)
            capture.start()
            try:
                self.assertTrue(received.wait(4))
                end=time.monotonic()+2
                while capture.status()['receivedMessages']<3 and time.monotonic()<end:time.sleep(.01)
            finally:
                capture.stop();done.set();worker.join()
            self.assertTrue(errors.empty())
        status=capture.status()
        self.assertFalse(status['connected'])
        self.assertGreaterEqual(status['disconnects'],1)
        self.assertEqual(status['receivedMessages'],3)
        files=capture.drain()
        self.assertEqual(sum(inspect_segment(t,r)[0] for t,r in files),3)
        self.assertEqual([body for _,raw in files for _,body in recordings(raw)],[p,q,q])

if __name__=='__main__':unittest.main()
