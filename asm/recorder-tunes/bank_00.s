; asm/recorder-tunes/bank_00.s
RECORDER_TUNE_REQUEST = $10     ; Confirm exact recorder request bit/value in Z_00.asm
SQUARE_DUTY_DECAY     = $86
SQUARE_SWEEP_OFF      = $7F
SQUARE_SILENT_DUTY    = $90
SQUARE_LEN_HIGH_0     = $08

; Separate playback state from TunePtr1 / NoteCounterTune1.
; Verify free RAM/ZP addresses in disassembly before building (do not leave at $00).
CustomTuneActive      = $061A
CustomTunePtr         = $062B
CustomTuneCounter     = $062C
CustomTuneLength      = $0632

.segment "ZORA_B0_RECORDER_TUNE"

ZORA_B0_RecorderTuneScript:
    .RES 64, $00

CheckCustomRecorderTune:
    LDA CustomTuneActive
    BNE @CheckStillRecorder
    LDA Tune1
    CMP #RECORDER_TUNE_REQUEST
    BEQ @StartCustomTune
    RTS

@CheckStillRecorder:
    LDA Tune1
    CMP #RECORDER_TUNE_REQUEST
    BEQ @StepCustomTune
    LDA #$00
    STA CustomTuneActive
    LDA Tune1
    RTS

@StartCustomTune:
    LDA #$01
    STA CustomTuneActive
    LDA #$00
    STA CustomTunePtr
    LDA #$01
    STA CustomTuneCounter

@StepCustomTune:
    PLA
    PLA
    DEC CustomTuneCounter
    BNE @HoldNote
    LDY CustomTunePtr
    INC CustomTunePtr
    LDA ZORA_B0_RecorderTuneScript, Y
    BEQ @EndCustomTune
    BMI @ReadLengthAndNote
    JSR EmitSquareNote1
    LDA #SQUARE_SWEEP_OFF
    STA Sq1Sweep_4005
    LDA #SQUARE_DUTY_DECAY
    STA Sq1Duty_4004
    LDA #$08
    STA CustomTuneCounter
    RTS

@ReadLengthAndNote:
    AND #$7F
    STA CustomTuneLength
    LDY CustomTunePtr
    INC CustomTunePtr
    LDA ZORA_B0_RecorderTuneScript, Y
    BEQ @EndCustomTune
    JSR EmitSquareNote1
    LDA #SQUARE_SWEEP_OFF
    STA Sq1Sweep_4005
    LDA #SQUARE_DUTY_DECAY
    STA Sq1Duty_4004
    LDA CustomTuneLength
    STA CustomTuneCounter
    RTS

@EndCustomTune:
    LDA #$00
    STA CustomTuneActive
    STA Tune1
    STA Sq1Timer_4006
    LDA #SQUARE_SILENT_DUTY
    STA Sq1Duty_4004
    LDA #SQUARE_LEN_HIGH_0
    STA Sq1Length_4007
    RTS

@HoldNote:
    RTS
