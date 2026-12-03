# -*- coding: utf-8 -*-
"""Sơ đồ Graphviz cho SDD Camera giám sát: kiến trúc, luồng xử lý khung hình và 6 quy trình nghiệp vụ."""
import subprocess, os

FONT = "DejaVu Sans"
HDR = f'''graph [fontname="{FONT}", fontsize=11, dpi=170, pad=0.2, nodesep=0.35, ranksep=0.4];
node [fontname="{FONT}", fontsize=10, shape=box, style="rounded,filled", fillcolor="#FFFFFF", color="#44546A", margin="0.14,0.07"];
edge [fontname="{FONT}", fontsize=9, color="#44546A", arrowsize=0.7];
'''
USER = '#E2EFDA'; APP = '#DDEBF7'; AI = '#FFF2CC'; DATA = '#EDEDED'; EXT = '#FCE4D6'

def start(n, t="Bắt đầu"): return f'{n} [label="{t}", shape=ellipse, fillcolor="#C6E0B4"];'
def end(n, t="Kết thúc"): return f'{n} [label="{t}", shape=ellipse, fillcolor="#F4B183"];'
def act(n, t, c=APP): return f'{n} [label="{t}", fillcolor="{c}"];'
def dec(n, t): return f'{n} [label="{t}", shape=diamond, style="filled", fillcolor="#FFE699", margin="0.05,0.05"];'

ARCH = HDR + '''
rankdir=TB; compound=true; newrank=true; ranksep=0.42; nodesep=0.3;
node [fontsize=12]; edge [fontsize=11]; graph [fontsize=13];
subgraph cluster_u { label="Tầng người dùng"; style="rounded,filled"; fillcolor="#F2F9EE"; color="#70AD47";
  u1 [label="Cán bộ quản lý\\n(CBQH)", fillcolor="#E2EFDA"];
  u2 [label="Quản trị hệ thống\\n(QTHT)", fillcolor="#E2EFDA"];
  br [label="Trình duyệt web (Web UI)\\nxem hình WebRTC/MSE, bảng, cảnh báo", fillcolor="#E2EFDA"];
  u1 -> br [arrowhead=none]; u2 -> br [arrowhead=none];
}
subgraph cluster_s { label="Nguồn hình ảnh"; style="rounded,filled"; fillcolor="#FDF2EA"; color="#ED7D31";
  cam [label="Camera giám sát\\n(RTSP, ISAPI)", fillcolor="#FCE4D6", shape=box3d];
  g2 [label="go2rtc\\nRTSP sang WebRTC/MSE", fillcolor="#FCE4D6"];
  cam -> g2 [label="RTSP"];
}
subgraph cluster_a { label="Dịch vụ AI giám sát (FastAPI)"; style="rounded,filled"; fillcolor="#EEF5FB"; color="#5B9BD5";
  api [label="Lớp API và xác thực\\nREST /api/v1, WebSocket /ws, SSE\\nphiên cookie HMAC, vai trò CBQH / QTHT", fillcolor="#DDEBF7"];
  vp [label="Bộ xử lý video theo camera\\n(đọc khung hình, điều phối vòng AI)", fillcolor="#DDEBF7"];
  det [label="Mô hình phát hiện người\\nvà bám vết", fillcolor="#FFF2CC"];
  fe [label="Mô hình nhận diện\\nkhuôn mặt", fillcolor="#FFF2CC"];
  zf [label="Lọc theo vùng điểm danh", fillcolor="#DDEBF7"];
  pr [label="Dấu vết hiện diện\\n(đi chậm, về sớm, vắng)", fillcolor="#DDEBF7"];
  at [label="Điểm danh theo\\nthời khoá biểu", fillcolor="#DDEBF7"];
  sf [label="Giám sát an toàn\\n(vùng cấm, vạch)", fillcolor="#DDEBF7"];
  ev [label="Kho sự kiện thống nhất (EventStore)\\nxác nhận xử lý, clip, SSE", fillcolor="#DDEBF7"];
  cc [label="Đồng bộ giờ camera (NTP)\\nvà dọn dữ liệu cũ (retention)", fillcolor="#DDEBF7"];
}
subgraph cluster_d { label="Tầng dữ liệu (thư mục data/)"; style="rounded,filled"; fillcolor="#F5F5F5"; color="#7F7F7F";
  cfg [label="Cấu hình: camera,\\nvùng, thời khoá biểu,\\ntài khoản", fillcolor="#EDEDED"];
  fdb [label="Hồ sơ và mẫu\\nkhuôn mặt", fillcolor="#EDEDED"];
  logs [label="Biên bản điểm danh\\nvà ảnh bằng chứng", fillcolor="#EDEDED"];
  evs [label="Sự kiện, ảnh\\nvà clip", fillcolor="#EDEDED"];
}
{rank=same; cam; api;}
{rank=same; g2; vp;}
{rank=same; det; fe;}
{rank=same; pr; at; sf;}
{rank=same; ev; cc;}
br -> api [label="HTTPS, WS, SSE"];
cam -> g2; g2 -> br [style=dashed, label="luồng hình\\nqua /go2rtc/", constraint=false];
api -> vp; cam -> vp [style=invis];
g2 -> vp [style=invis];
vp -> det; vp -> fe; det -> zf; fe -> zf; zf -> pr; zf -> at; zf -> sf;
pr -> ev; at -> ev; sf -> ev;
ev -> cfg [style=invis];
api -> g2 [style=dashed, label="đăng ký nguồn", constraint=false];
cam -> vp [label="RTSP", constraint=false];
cc -> cam [label="ISAPI", style=dashed, constraint=false];
ev -> evs; at -> logs; fe -> fdb; api -> cfg [constraint=false];
{rank=same; cfg; fdb; logs; evs;}
}
'''

PIPE = HDR + '''
rankdir=TB; ranksep=0.32; nodesep=0.35;
''' + act("s1", "1. Nhận khung hình\\n(RTSP / tệp video)", EXT) \
    + act("s2a", "2a. Phát hiện người\\nvà bám vết", AI) + act("s2b", "2b. Nhận diện\\nkhuôn mặt", AI) \
    + act("s3", "3. Lọc theo vùng điểm danh\\n→ sĩ số trong vùng") \
    + act("s4", "4. Ghi dấu vết hiện diện\\ntừng quân nhân") \
    + act("s5", "5. Soi vùng cấm /\\nvạch an toàn") \
    + act("s6", "6. Chốt mốc điểm danh\\nkhi hết cửa sổ") \
    + act("s7", "7. Kho sự kiện thống nhất\\n(ảnh, clip, JSON)", DATA) \
    + act("o1", "WebSocket /ws\\nkhung hình, kết quả", USER) + act("o2", "SSE /events/stream\\nsự kiện", USER) + '''
s1 -> s2a; s1 -> s2b; s2a -> s3; s2b -> s3; s3 -> s4; s3 -> s5; s4 -> s6; s5 -> s7; s6 -> s7;
s3 -> o1 [style=dashed]; s7 -> o2;
{rank=same; s2a; s2b}
}
'''

P1 = HDR + '''
rankdir=TB;
''' + start("s") + act("a1", "QTHT khai ca huấn luyện trong thời khoá biểu\\n(giờ bắt đầu, kết thúc, quân số, dung sai, camera)", USER) \
    + act("a2", "Vòng nền kiểm tra ca đang hiệu lực hôm nay\\n(phạm vi ngày, thứ trong tuần, ca đêm qua nửa đêm)") \
    + dec("d1", "Đến cửa sổ\\nđầu giờ hoặc cuối giờ?") \
    + act("a3", "Mở phiên điểm danh N phút\\n(mặc định 5 phút), gắn camera của ca") \
    + act("a4", "Mỗi lượt quét: nhận diện khuôn mặt trong vùng điểm danh,\\ncộng dồn quân nhân có mặt (tối thiểu 3 lượt quét)", AI) \
    + act("a5", "Giữ khung hình tốt nhất trong 5 giây cuối\\ncủa cửa sổ làm ảnh bằng chứng", AI) \
    + dec("d2", "Hết cửa sổ?") \
    + act("a6", "Chốt mốc: có mặt / vắng, số lượt quét,\\nlưu ảnh bằng chứng có đóng dấu giờ camera", DATA) \
    + act("a7", "Ghi biên bản điểm danh (attendance_logs),\\nđối chiếu đầu giờ và cuối giờ của ca", DATA) \
    + act("a8", "Cán bộ xem Lịch và tiến độ, Nhật ký điểm danh,\\nmở chi tiết và ảnh bằng chứng", USER) + end("e") + '''
s->a1->a2->d1; d1->a3 [label="có"]; d1->a2 [label="chưa", style=dashed];
a3->a4->a5->d2; d2->a4 [label="chưa", style=dashed]; d2->a6 [label="rồi"];
a6->a7->a8->e;
}
'''

P2 = HDR + '''
rankdir=TB;
''' + start("s") + act("a1", "Trong cả buổi: mỗi lượt quét ghi mốc thấy đầu tiên,\\nmốc thấy cuối cùng và số lượt quét của từng người", AI) \
    + dec("d0", "Người đủ số lượt quét tối thiểu\\nvà trải dài đủ thời gian?") \
    + act("a2", "Xếp trạng thái: Không tham gia (vắng)", DATA) \
    + dec("d1", "Mốc thấy đầu tiên\\nsau giờ bắt đầu + dung sai?") \
    + act("a3", "Vi phạm Đi chậm (số phút chậm)\\nphát sự kiện LATE đúng một lần", AI) \
    + dec("d2", "Đã qua (giờ kết thúc − dung sai)\\nvà mốc thấy cuối cùng trước đó?") \
    + act("a4", "Vi phạm Về sớm (số phút về sớm)\\nphát sự kiện EARLY_LEAVE", AI) \
    + act("a5", "Trạng thái Đủ giờ", DATA) \
    + act("a6", "Chốt cuối buổi: bảng từng quân nhân kèm tổng hợp\\n(đủ giờ, đi chậm, về sớm, không tham gia)", DATA) \
    + act("a7", "Cán bộ xem bảng vi phạm giờ giấc\\ntrong chi tiết ca và nhật ký điểm danh", USER) + end("e") + '''
s->a1->d0; d0->a2 [label="không"]; d0->d1 [label="có"];
d1->a3 [label="có"]; d1->d2 [label="không"]; a3->d2;
d2->a4 [label="có"]; d2->a5 [label="không"];
a2->a6; a4->a6; a5->a6; a6->a7->e;
}
'''

P3 = HDR + '''
rankdir=TB;
''' + start("s") + act("a1", "QTHT vẽ vùng cấm (đa giác) hoặc vạch an toàn (2 điểm)\\ntrên khung hình camera, đặt luật và lưu", USER) \
    + act("a2", "Mỗi khung hình: phát hiện người, bám vết,\\nlấy điểm chân của khung bao", AI) \
    + dec("d1", "Điểm chân nằm trong vùng cấm\\nhoặc cắt qua vạch?") \
    + act("a3", "Áp biên độ trễ (hysteresis), số khung liên tục tối thiểu\\nvà thời gian đứng tối thiểu để loại rung nhiễu") \
    + dec("d2", "Biên bản vùng đang mở?") \
    + act("a4", "Mở biên bản mới: sự kiện INTRUSION (mức nghiêm trọng),\\nlưu ảnh, quay đoạn clip, đẩy SSE và WebSocket", DATA) \
    + act("a5", "Gộp vào biên bản đang mở: cập nhật tên người\\nvừa định danh, số người tăng", DATA) \
    + act("a6", "Vùng trống đủ thời gian chờ: đóng biên bản", DATA) \
    + act("a7", "Trung tâm giám sát an toàn hiện cảnh báo đỏ;\\ncán bộ xem ảnh, clip và xác nhận xử lý", USER) + end("e") + '''
s->a1->a2->d1; d1->a2 [label="không", style=dashed]; d1->a3 [label="có"];
a3->d2; d2->a4 [label="chưa"]; d2->a5 [label="rồi"];
a4->a7; a5->a7; a7->a6 [style=dashed]; a7->e;
}
'''

P4 = HDR + '''
rankdir=TB;
''' + start("s") + act("a1", "QTHT mở Đăng ký khuôn mặt, nhập họ tên, số hiệu,\\ncấp bậc, đơn vị", USER) \
    + act("a2", "Chọn nguồn ảnh: chụp từ webcam hoặc tải ảnh lên", USER) \
    + act("a3", "API /api/faces/register (quyền QTHT):\\ngiải mã ảnh, kiểm tra ảnh hợp lệ") \
    + act("a4", "Mô hình nhận diện khuôn mặt: phát hiện mặt,\\ntrích đặc trưng (embedding), chuẩn hoá", AI) \
    + dec("d1", "Tìm thấy đúng\\nmột khuôn mặt rõ?") \
    + act("x", "Báo lỗi 400: yêu cầu chụp lại", DATA) \
    + act("a5", "Lưu hồ sơ quân nhân, ảnh đại diện\\nvà mẫu đặc trưng vào kho khuôn mặt", DATA) \
    + act("a6", "Tăng cường mẫu: chụp nhanh từ chính camera (20 giây)\\nhoặc gán mặt chưa xác định cho quân nhân", AI) \
    + act("a7", "Danh sách quân nhân đã đăng ký cập nhật;\\nvòng AI dùng ngay để định danh", USER) + end("e") + '''
s->a1->a2->a3->a4->d1; d1->x [label="không"]; d1->a5 [label="có"]; x->a2 [style=dashed];
a5->a6->a7->e;
}
'''

P5 = HDR + '''
rankdir=TB;
''' + start("s") + act("a1", "QTHT thêm / sửa camera: mã, tên, nguồn (RTSP hoặc tệp),\\nkhu vực, FPS, bật dùng", USER) \
    + act("a2", "API /api/v1/cameras kiểm tra dữ liệu (422 nếu sai),\\nlưu cameras.json") \
    + act("a3", "Đăng ký nguồn xuống go2rtc;\\nđọc giờ camera qua ISAPI, đo độ lệch so với máy chủ", EXT) \
    + dec("d1", "Lệch giờ quá ngưỡng?") \
    + act("a4", "Đồng bộ giờ camera theo NTP\\n(hoặc bù lệch khi ghi ảnh bằng chứng)", EXT) \
    + act("a5", "QTHT bấm Chạy: tạo bộ xử lý AI riêng cho camera", AI) \
    + act("a6", "QTHT vẽ vùng giám sát trên khung hình (đếm quân số,\\nvùng cấm, vạch an toàn) và lưu", USER) \
    + act("a7", "QTHT lập thời khoá biểu: ca, giờ, dung sai,\\nphạm vi ngày, camera áp dụng", USER) \
    + act("a8", "Cấu hình lưu vào data/*.json,\\náp dụng ngay cho vòng AI", DATA) + end("e") + '''
s->a1->a2->a3->d1; d1->a4 [label="có"]; d1->a5 [label="không"]; a4->a5;
a5->a6->a7->a8->e;
}
'''

P6 = HDR + '''
rankdir=TB;
''' + start("s") + act("a1", "Vòng AI phát sinh sự kiện: ABSENT, LATE, EARLY_LEAVE,\\nINTRUSION hoặc SYSTEM", AI) \
    + act("a2", "EventStore: gán mã, lưu ảnh, clip và ghi events.json\\n(giữ tối đa 500 sự kiện gần nhất)", DATA) \
    + act("a3", "Đẩy sự kiện qua SSE /api/v1/events/stream\\nvà WebSocket tới các trình duyệt đang mở", APP) \
    + act("a4", "Giao diện hiện thẻ cảnh báo, tăng số chuông thông báo", USER) \
    + act("a5", "Cán bộ mở ảnh, đoạn clip (/events/{id}/clip)\\nvà đánh giá sự việc", USER) \
    + act("a6", "Bấm Xác nhận xử lý, nhập ghi chú\\nPOST /api/v1/events/{id}/ack") \
    + dec("d1", "Sự kiện tồn tại?") \
    + act("x", "Trả 404", DATA) \
    + act("a7", "Ghi acked, người xác nhận, giờ, ghi chú;\\ngiảm số cảnh báo chưa xử lý", DATA) \
    + act("a8", "Lịch sử vi phạm: lọc theo ngày, loại, camera,\\ntrạng thái; xem lại ảnh và clip", USER) + end("e") + '''
s->a1->a2->a3->a4->a5->a6->d1; d1->x [label="không"]; d1->a7 [label="có"];
a7->a8->e; x->e [style=dashed];
}
'''

def render(name, src, outdir):
    os.makedirs(outdir, exist_ok=True)
    dotf = os.path.join(outdir, name + ".dot"); png = os.path.join(outdir, name + ".png")
    open(dotf, "w", encoding="utf-8").write("digraph G {\n" + src)
    subprocess.run(["dot", "-Tpng", dotf, "-o", png], check=True)
    return png

def build_all(outdir):
    return {k: render(k, v, outdir) for k, v in
            dict(arch=ARCH, pipe=PIPE, p1=P1, p2=P2, p3=P3, p4=P4, p5=P5, p6=P6).items()}

if __name__ == "__main__":
    print(build_all(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_build")))
