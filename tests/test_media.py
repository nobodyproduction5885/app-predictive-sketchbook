import io
import json
import zipfile
import pytest
from PIL import Image
from sketchbook.media import encode_clip, decode_video, frames_zip, contact_sheet, run_media, executable
from sketchbook.errors import AppError
from conftest import png


@pytest.mark.parametrize('kind',['mp4','webm','gif'])
def test_real_encoder_and_probe(book,kind):
    _,_,store,aid,_=book
    clip=store.add_clip(aid,[png((20,30,40,255)),png((150,160,170,255))],[6,6],24,'Two drawings',{})
    data,result=encode_clip(store,clip,kind,'ffmpeg','ffprobe')
    assert len(data)>200
    assert result['dimensions']==[64,64]
    assert result['expected_frames']==12
    assert result['observed_frames']>0
    assert abs(result['duration_seconds']-.5)<.08
    if kind!='gif':
        images,ticks,meta=decode_video(data,24,12,'ffmpeg','ffprobe')
        assert sum(ticks)==12
        assert len(images)==6
        assert meta['source_dimensions']==[64,64]


def test_exports_keep_timing_and_contact_image(book):
    _,_,store,aid,_=book
    clip=store.add_clip(aid,[png(),png((20,40,60,255))],[3,7],24,'Timing',{})
    first=frames_zip(store,clip);assert first==frames_zip(store,clip)
    with zipfile.ZipFile(io.BytesIO(first)) as archive:
        assert json.loads(archive.read('timing.json'))['frames'][1]['ticks']==7
    image=Image.open(io.BytesIO(contact_sheet(store,clip)))
    assert image.size==(960,210)


@pytest.mark.parametrize('fps,cadence',[(24,7),(0,1),(24,0),(61,1)])
def test_bad_rate_rejected_before_decode(fps,cadence):
    with pytest.raises(AppError):decode_video(b'bad',fps,cadence,'ffmpeg','ffprobe')


def test_bad_media_and_missing_encoder(book):
    with pytest.raises(AppError):decode_video(b'not video',24,12,'ffmpeg','ffprobe')
    with pytest.raises(AppError):executable('a-nonexistent-program-sketchbook-126791')
    _,_,store,aid,_=book
    clip=store.add_clip(aid,[png()],[1],24,'Static',{})
    with pytest.raises(AppError):encode_clip(store,clip,'exe','ffmpeg','ffprobe')
