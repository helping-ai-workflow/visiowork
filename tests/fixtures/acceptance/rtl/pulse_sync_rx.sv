// Destination side: synchronize toggle_a into clk_b, then a change against the previous value is one pulse_b.
`timescale 1ns / 1ps

module pulse_sync_rx #(
  parameter SYNC_STAGES = 2,
  parameter RESET_VALUE = 1
) (
  input  logic clk_b,
  input  logic rst_b_n,
  input  logic toggle_a,
  output logic pulse_b
);
  logic toggle_b;      // synchronized toggle
  logic toggle_b_q;    // previous value of toggle_b

  pulse_sync_chain #(.SYNC_STAGES(SYNC_STAGES), .RESET_VALUE(RESET_VALUE)) u_sync (
    .clk(clk_b), .rst_n(rst_b_n), .d(toggle_a), .q(toggle_b)
  );

  always_ff @(posedge clk_b or negedge rst_b_n) begin
    if (!rst_b_n) toggle_b_q <= (RESET_VALUE != 0);
    else          toggle_b_q <= toggle_b;
  end

  assign pulse_b = toggle_b ^ toggle_b_q;
endmodule
