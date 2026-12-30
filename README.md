# Cuckoo IoT for Home Assistant

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nrurnru&repository=ha-cuckoo&category=integration)
<br>
[![HACS](https://img.shields.io/badge/HACS-Integration-41BDF5.svg)](https://hacs.xyz/) 

쿠쿠 IoT 계정의 밥솥 상태를 보여 주는 비공식 읽기 전용 통합입니다.

## 설치

1. **HACS → 사용자 지정 저장소**에 이 저장소를 추가(유형: 통합)하고 설치합니다. 수동 설치 시 `custom_components/cuckoo_iot`를 `/config/custom_components/`에 복사합니다.
2. **설정 → 기기 및 서비스 → 통합 추가 → Cuckoo IoT**에서 쿠쿠 계정으로 로그인합니다.

## 엔티티

| 엔티티 | 표시 내용 |
| --- | --- |
| 동작 상태 | 동작 없음 · 취사 중 · 보온 중 |
| 취사 메뉴 | 메뉴 이름(고압 백미 등) |
| 남은 시간 | 분 단위 |
| 보온 경과 시간 | 분 단위 |
| 뚜껑 | 열림 · 닫힘 |
| 연결 상태 | 온라인 · 오프라인 |

---

> **면책** 이 통합은 쿠쿠와 무관한 비공식 프로젝트이며 **CRP-NHTRNL0610TFGW**에서만 테스트했습니다. 사용 중 발생하는 어떤 결과(기기 오작동, 계정 제한, 데이터 손실 등)에 대해서 제작자는 책임지지 않으며, 사용은 전적으로 본인 책임입니다.
