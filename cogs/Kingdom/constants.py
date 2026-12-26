RESOURCES = ("gold", "wood", "stone", "food", "iron", "gems", "research")
RESOURCE_LABELS = {"gold":"Vàng","wood":"Gỗ","stone":"Đá","food":"Lương thực","iron":"Sắt","gems":"Ngọc","research":"Điểm nghiên cứu"}
STARTING_RESOURCES = {"gold":1200,"wood":700,"stone":600,"food":900,"iron":100,"gems":20,"research":0}
BUILDINGS = {
 "citadel":{"name":"Thành chính","category":"special","cost":{"gold":500,"wood":300,"stone":300},"time":60,"max":10,"effect":"Mở khóa công trình và tăng sức chứa."},
 "house":{"name":"Nhà dân","category":"economy","cost":{"gold":100,"wood":80},"time":20,"max":10,"effect":"Tăng sức chứa dân số."},
 "farm":{"name":"Nông trại","category":"economy","cost":{"gold":80,"wood":60},"time":25,"max":10,"effect":"Sản xuất lương thực."},
 "lumber_mill":{"name":"Xưởng gỗ","category":"economy","cost":{"gold":100,"wood":40},"time":30,"max":10,"effect":"Sản xuất gỗ."},
 "quarry":{"name":"Mỏ đá","category":"economy","cost":{"gold":120,"wood":50},"time":35,"max":10,"effect":"Sản xuất đá."},
 "iron_mine":{"name":"Mỏ sắt","category":"economy","cost":{"gold":180,"wood":100,"stone":100},"time":50,"max":10,"effect":"Sản xuất sắt."},
 "warehouse":{"name":"Kho tài nguyên","category":"economy","cost":{"gold":150,"wood":100,"stone":50},"time":35,"max":10,"effect":"Tăng giới hạn lưu trữ."},
 "market":{"name":"Chợ","category":"economy","cost":{"gold":200,"wood":100},"time":40,"max":10,"effect":"Mở giao thương."},
 "barracks":{"name":"Doanh trại","category":"military","cost":{"gold":180,"wood":150,"stone":80},"time":45,"max":10,"effect":"Huấn luyện bộ binh."},
 "archery_range":{"name":"Trường cung","category":"military","cost":{"gold":200,"wood":180},"time":45,"max":10,"effect":"Mở khóa cung thủ."},
 "stables":{"name":"Chuồng ngựa","category":"military","cost":{"gold":300,"wood":180,"food":100},"time":60,"max":10,"effect":"Mở khóa kỵ binh."},
 "blacksmith":{"name":"Lò rèn","category":"military","cost":{"gold":250,"wood":100,"stone":150,"iron":40},"time":60,"max":10,"effect":"Tăng hiệu quả quân đội."},
 "watchtower":{"name":"Tháp canh","category":"military","cost":{"gold":120,"wood":80,"stone":100},"time":30,"max":10,"effect":"Tăng phòng thủ."},
 "walls":{"name":"Tường thành","category":"military","cost":{"gold":200,"stone":300},"time":60,"max":10,"effect":"Tăng phòng thủ thành."},
 "academy":{"name":"Học viện","category":"technology","cost":{"gold":250,"wood":100,"stone":150},"time":70,"max":10,"effect":"Mở nghiên cứu công nghệ."},
 "library":{"name":"Thư viện","category":"technology","cost":{"gold":200,"wood":180},"time":60,"max":10,"effect":"Tăng điểm nghiên cứu."},
 "observatory":{"name":"Đài thiên văn","category":"technology","cost":{"gold":350,"wood":100,"stone":200},"time":90,"max":10,"effect":"Tăng hiệu quả nghiên cứu."},
 "port":{"name":"Cảng","category":"special","cost":{"gold":400,"wood":300,"stone":150},"time":90,"max":10,"effect":"Mở khóa nội dung hàng hải."},
 "temple":{"name":"Đền thờ","category":"special","cost":{"gold":350,"stone":300},"time":90,"max":10,"effect":"Tăng hạnh phúc và ổn định."},
 "wonder":{"name":"Kỳ quan","category":"special","cost":{"gold":3000,"wood":1500,"stone":2000,"iron":500},"time":600,"max":5,"effect":"Tăng uy danh và điểm xếp hạng."},
}
UNITS = {
 "infantry":{"name":"Bộ binh","attack":10,"defense":12,"speed":1.0,"cost":{"gold":25,"food":10,"iron":1},"upkeep":{"food":1},"building":"barracks"},
 "archer":{"name":"Cung thủ","attack":14,"defense":6,"speed":1.1,"cost":{"gold":35,"wood":2,"food":12},"upkeep":{"food":1},"building":"archery_range"},
 "cavalry":{"name":"Kỵ binh","attack":22,"defense":15,"speed":1.6,"cost":{"gold":70,"food":25,"iron":3},"upkeep":{"food":2},"building":"stables"},
 "siege":{"name":"Công thành","attack":35,"defense":4,"speed":0.5,"cost":{"gold":100,"wood":30,"iron":8},"upkeep":{"food":2},"building":"blacksmith"},
 "scout":{"name":"Trinh sát","attack":3,"defense":3,"speed":2.0,"cost":{"gold":20,"food":5},"upkeep":{"food":1},"building":"barracks"},
}
TECHS = {
 "agriculture":{"name":"Nông nghiệp","cost":{"gold":150,"research":30},"time":120,"requires":[],"effects":{"food_bonus":0.1}},
 "mining":{"name":"Khai khoáng","cost":{"gold":200,"research":40},"time":180,"requires":[],"effects":{"stone_bonus":0.1,"iron_bonus":0.1}},
 "construction":{"name":"Kiến trúc","cost":{"gold":250,"research":60},"time":240,"requires":[],"effects":{"build_speed":0.1}},
 "trade":{"name":"Thương mại","cost":{"gold":250,"research":60},"time":240,"requires":[],"effects":{"market_fee":-0.02}},
 "military":{"name":"Quân sự","cost":{"gold":300,"research":80},"time":300,"requires":[],"effects":{"army_bonus":0.1}},
 "logistics":{"name":"Hậu cần","cost":{"gold":300,"research":80},"time":300,"requires":[],"effects":{"march_speed":0.1}},
 "naval":{"name":"Hàng hải","cost":{"gold":400,"research":100},"time":360,"requires":["trade"],"effects":{"port_bonus":0.1}},
}
QUESTS = {
 "first_collect":{"name":"Thu hoạch đầu tiên","description":"Thu hoạch tài nguyên một lần.","goal":1,"reward":{"gold":150,"wood":50},"kind":"collect"},
 "builder":{"name":"Bắt đầu xây dựng","description":"Hoàn thành một công trình.","goal":1,"reward":{"gold":200,"stone":50},"kind":"build"},
 "recruit":{"name":"Tập hợp quân đội","description":"Huấn luyện ít nhất 10 đơn vị.","goal":10,"reward":{"gold":250,"food":100},"kind":"recruit"},
 "explorer":{"name":"Chân trời mới","description":"Khám phá 5 ô bản đồ.","goal":5,"reward":{"gold":200,"gems":2},"kind":"explore"},
 "citadel_2":{"name":"Thành trì vững mạnh","description":"Nâng Thành chính lên cấp 2.","goal":1,"reward":{"gold":250,"gems":3},"kind":"citadel2"},
 "researcher":{"name":"Nhà nghiên cứu","description":"Hoàn thành một công nghệ.","goal":1,"reward":{"gold":200,"research":20},"kind":"research"},
 "conqueror":{"name":"Chiến thắng đầu tiên","description":"Thắng một trận chiến.","goal":1,"reward":{"gold":300,"food":150},"kind":"victory"},
 "allied":{"name":"Sức mạnh đoàn kết","description":"Thành lập hoặc gia nhập liên minh.","goal":1,"reward":{"gold":200,"gems":2},"kind":"alliance"},
 "wonder_builder":{"name":"Kỳ quan thế giới","description":"Hoàn thành một kỳ quan.","goal":1,"reward":{"gold":500,"gems":5},"kind":"wonder"},
}

RESOURCE_ICONS = {"gold":"🪙","wood":"🪵","stone":"🪨","food":"🌾","iron":"⛓️","gems":"💎","research":"🔬"}
BUILDING_UNLOCKS = {"archery_range":2,"stables":2,"blacksmith":2,"academy":2,"library":2,"temple":2,"observatory":3,"port":3,"wonder":5}
BUILDING_CATEGORIES = {"economy":"Kinh tế","military":"Quân sự","technology":"Công nghệ","special":"Đặc biệt"}
BUILDING_ICONS = {"citadel":"🏰","house":"🏠","farm":"🌾","lumber_mill":"🪵","quarry":"🪨","iron_mine":"⛏️","warehouse":"📦","market":"🛒","barracks":"🛡️","archery_range":"🏹","stables":"🐎","blacksmith":"⚒️","watchtower":"🗼","walls":"🧱","academy":"🎓","library":"📚","observatory":"🔭","port":"⚓","temple":"⛪","wonder":"🌟"}
UNIT_ICONS = {"infantry":"🗡️","archer":"🏹","cavalry":"🐎","siege":"💣","scout":"🔭"}
TECH_EFFECT_LABELS = {"food_bonus":"Lương thực","stone_bonus":"Đá","iron_bonus":"Sắt","build_speed":"Tốc độ xây","market_fee":"Phí chợ","army_bonus":"Sức mạnh quân","march_speed":"Tốc độ hành quân","port_bonus":"Cảng"}
ACHIEVEMENT_NAMES = {"first_kingdom":"🏰 Lập đế chế","first_victory":"⚔️ Chiến thắng đầu tiên","citadel_2":"🏯 Thành chính cấp 2","first_research":"🔬 Nghiên cứu đầu tiên","first_alliance":"🤝 Liên minh đầu tiên","prestige_500":"👑 500 uy danh","development_100":"📈 Phát triển 100"}
KINGDOM_NAME_PARTS = (("Vương quốc","Đế chế","Công quốc","Thành bang","Lãnh địa"),("Ánh Dương","Hắc Long","Bạch Hổ","Thiên Phong","Kim Sư","Xích Phượng","Lam Hải","Thanh Sơn","Tinh Vân","Hỏa Diệm","Ngân Nguyệt","Cự Thạch"))
