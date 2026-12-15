// Textbook toggle pulse synchronizer: one pulse_a (clk_a) becomes one pulse_b (clk_b).
// Assumption: pulses are at least ~3 clk_b periods apart (otherwise the toggles merge and pulses are lost).
`timescale 1ns / 1ps

module pulse_sync_example #(
  parameter SYNC_STAGES = 2,
  parameter RESET_VALUE = 1
) (
  input  logic clk_a,
  input  logic rst_a_n,
  input  logic pulse_a,
  input  logic clk_b,
  input  logic rst_b_n,
  output logic pulse_b
);
  logic toggle_a;

  pulse_sync_tx #(.RESET_VALUE(RESET_VALUE)) u_tx (.clk_a, .rst_a_n, .pulse_a, .toggle_a);
  pulse_sync_rx #(.SYNC_STAGES(SYNC_STAGES), .RESET_VALUE(RESET_VALUE)) u_rx (.clk_b, .rst_b_n, .toggle_a, .pulse_b);
endmodule
