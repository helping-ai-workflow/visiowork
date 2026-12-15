// Source side of a toggle pulse synchronizer: every pulse_a flips toggle_a (clk_a domain).
`timescale 1ns / 1ps

module pulse_sync_tx #(
  parameter RESET_VALUE = 1
) (
  input  logic clk_a,
  input  logic rst_a_n,
  input  logic pulse_a,
  output logic toggle_a
);
  always_ff @(posedge clk_a or negedge rst_a_n) begin
    if (!rst_a_n) toggle_a <= (RESET_VALUE != 0);
    else          toggle_a <= toggle_a ^ pulse_a;
  end
endmodule
