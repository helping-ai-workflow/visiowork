// Two-or-more flip-flop synchronizer for one bit (async reset, reset value selectable).
`timescale 1ns / 1ps

module pulse_sync_chain #(
  parameter SYNC_STAGES = 2,
  parameter RESET_VALUE = 1
) (
  input  logic clk,
  input  logic rst_n,
  input  logic d,
  output logic q
);
  logic [SYNC_STAGES-1:0] sync_regs;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) sync_regs <= (RESET_VALUE != 0) ? {SYNC_STAGES{1'b1}} : {SYNC_STAGES{1'b0}};
    else        sync_regs <= {sync_regs[SYNC_STAGES-2:0], d};
  end

  assign q = sync_regs[SYNC_STAGES-1];
endmodule
