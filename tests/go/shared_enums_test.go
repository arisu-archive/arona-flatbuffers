package shared_enums_test

import (
	"maps"
	"testing"

	"github.com/arisu-archive/arona-flatbuffers/go/excel"
	"github.com/arisu-archive/arona-flatbuffers/go/flatdata"
)

func TestStatTypeValuesAndIdentity(t *testing.T) {
	t.Parallel()

	// Compile-time identity between excel.StatType and flatdata.StatType.
	const (
		_ flatdata.StatType = excel.StatTypeNone
		_ excel.StatType    = flatdata.StatTypeNone
		_ flatdata.StatType = excel.StatTypeAttackPower
		_ excel.StatType    = flatdata.StatTypeDefensePower
		_ flatdata.StatType = excel.StatTypeHealPower
		_ excel.StatType    = flatdata.StatTypeMoveSpeed
	)

	if got := len(flatdata.EnumNamesStatType); got != 102 {
		t.Fatalf("len(flatdata.EnumNamesStatType) = %d, want 102", got)
	}
	if !maps.Equal(excel.EnumNamesStatType, flatdata.EnumNamesStatType) {
		t.Fatalf("excel.EnumNamesStatType differs from flatdata.EnumNamesStatType")
	}
	if !maps.Equal(excel.EnumValuesStatType, flatdata.EnumValuesStatType) {
		t.Fatalf("excel.EnumValuesStatType differs from flatdata.EnumValuesStatType")
	}

	expected := map[string]flatdata.StatType{
		"None":         0,
		"MaxHP":        1,
		"AttackPower":  2,
		"DefensePower": 3,
		"HealPower":    4,
		"MoveSpeed":    13,
	}
	for name, want := range expected {
		if got, ok := excel.EnumValuesStatType[name]; !ok || got != want {
			t.Errorf("excel.EnumValuesStatType[%q] = (%v, %v), want (%v, true)", name, got, ok, want)
		}
		if got := excel.StatType(want).String(); got != name {
			t.Errorf("excel.StatType(%d).String() = %q, want %q", want, got, name)
		}
	}

	// Ensure the six wrong minigame-only StatType names are absent.
	for _, wrong := range []string{
		"AttackRange",
		"CriticalRate",
		"EvasionRate",
		"Hp",
		"LifeStealRate",
		"ShotTime",
	} {
		if _, exists := flatdata.EnumValuesStatType[wrong]; exists {
			t.Errorf("flatdata.EnumValuesStatType unexpectedly contains minigame-only member %q", wrong)
		}
		if _, exists := excel.EnumValuesStatType[wrong]; exists {
			t.Errorf("excel.EnumValuesStatType unexpectedly contains minigame-only member %q", wrong)
		}
	}
}

func TestSiblingConditionEnumsIdentity(t *testing.T) {
	t.Parallel()

	const (
		_ flatdata.ConquestConditionType      = excel.ConquestConditionTypeNone
		_ excel.ConquestConditionType         = flatdata.ConquestConditionTypeNone
		_ flatdata.MultipleConditionCheckType = excel.MultipleConditionCheckTypeAnd
		_ excel.MultipleConditionCheckType    = flatdata.MultipleConditionCheckTypeOr
	)

	if !maps.Equal(excel.EnumNamesConquestConditionType, flatdata.EnumNamesConquestConditionType) {
		t.Fatalf("ConquestConditionType EnumNames mismatch")
	}
	if !maps.Equal(excel.EnumValuesConquestConditionType, flatdata.EnumValuesConquestConditionType) {
		t.Fatalf("ConquestConditionType EnumValues mismatch")
	}
	if !maps.Equal(excel.EnumNamesMultipleConditionCheckType, flatdata.EnumNamesMultipleConditionCheckType) {
		t.Fatalf("MultipleConditionCheckType EnumNames mismatch")
	}
	if !maps.Equal(excel.EnumValuesMultipleConditionCheckType, flatdata.EnumValuesMultipleConditionCheckType) {
		t.Fatalf("MultipleConditionCheckType EnumValues mismatch")
	}
	if got := excel.MultipleConditionCheckTypeOr.String(); got != "Or" {
		t.Fatalf("excel.MultipleConditionCheckTypeOr.String() = %q, want %q", got, "Or")
	}
}

func TestExcelTableScalarAndVectorRoundTrip(t *testing.T) {
	t.Parallel()

	apc := &excel.ApcSlotDefineExcelDto{
		ApcSlotDefineID:    101,
		ApcSlotSquadType01: []flatdata.SquadType{flatdata.SquadTypeMain, excel.SquadTypeSupport},
		StatType01:         flatdata.StatTypeAttackPower,
		StatType02:         excel.StatTypeMoveSpeed,
		StatType03:         flatdata.StatTypeHealPower,
	}
	apcBytes, err := apc.Marshal()
	if err != nil {
		t.Fatalf("ApcSlotDefineExcelDto.Marshal() error = %v", err)
	}

	rawApc := excel.GetRootAsApcSlotDefineExcel(apcBytes, 0)
	if got := rawApc.StatType01(); got != flatdata.StatTypeAttackPower {
		t.Errorf("rawApc.StatType01() = %v, want %v", got, flatdata.StatTypeAttackPower)
	}
	if got := rawApc.StatType02(); got != flatdata.StatTypeMoveSpeed {
		t.Errorf("rawApc.StatType02() = %v, want %v", got, flatdata.StatTypeMoveSpeed)
	}
	if got := rawApc.ApcSlotSquadType01Length(); got != 2 {
		t.Fatalf("rawApc.ApcSlotSquadType01Length() = %d, want 2", got)
	}
	if got := rawApc.ApcSlotSquadType01(1); got != flatdata.SquadTypeSupport {
		t.Errorf("rawApc.ApcSlotSquadType01(1) = %v, want %v", got, flatdata.SquadTypeSupport)
	}

	helperApc := excel.GetFlatDataByName("apcslotdefineexcel")
	apcOut, ok := helperApc.(*excel.ApcSlotDefineExcelDto)
	if !ok {
		t.Fatalf("GetFlatDataByName(apcslotdefineexcel) = %T, want *excel.ApcSlotDefineExcelDto", helperApc)
	}
	if err := apcOut.Unmarshal(apcBytes); err != nil {
		t.Fatalf("ApcSlotDefineExcelDto.Unmarshal() error = %v", err)
	}
	if apcOut.StatType01 != flatdata.StatTypeAttackPower || apcOut.StatType03 != excel.StatTypeHealPower {
		t.Errorf("unmarshaled ApcSlotDefineExcelDto stats = (%v, %v)", apcOut.StatType01, apcOut.StatType03)
	}

	raid := &excel.MultiFloorRaidStatChangeExcelDto{
		StatChangeID: 202,
		StatType:     []excel.StatType{flatdata.StatTypeAttackPower, excel.StatTypeMoveSpeed, flatdata.StatTypeDefensePower},
	}
	raidBytes, err := raid.Marshal()
	if err != nil {
		t.Fatalf("MultiFloorRaidStatChangeExcelDto.Marshal() error = %v", err)
	}

	rawRaid := excel.GetRootAsMultiFloorRaidStatChangeExcel(raidBytes, 0)
	if got := rawRaid.StatTypeLength(); got != 3 {
		t.Fatalf("rawRaid.StatTypeLength() = %d, want 3", got)
	}
	if got := rawRaid.StatType(1); got != flatdata.StatTypeMoveSpeed {
		t.Errorf("rawRaid.StatType(1) = %v, want %v", got, flatdata.StatTypeMoveSpeed)
	}

	helperRaid := excel.GetFlatDataByName("multifloorraidstatchangeexcel")
	raidOut, ok := helperRaid.(*excel.MultiFloorRaidStatChangeExcelDto)
	if !ok {
		t.Fatalf("GetFlatDataByName(multifloorraidstatchangeexcel) = %T, want *excel.MultiFloorRaidStatChangeExcelDto", helperRaid)
	}
	if err := raidOut.Unmarshal(raidBytes); err != nil {
		t.Fatalf("MultiFloorRaidStatChangeExcelDto.Unmarshal() error = %v", err)
	}
	if len(raidOut.StatType) != 3 || raidOut.StatType[0] != flatdata.StatTypeAttackPower || raidOut.StatType[2] != excel.StatTypeDefensePower {
		t.Errorf("unmarshaled MultiFloorRaidStatChangeExcelDto.StatType = %v", raidOut.StatType)
	}
}
